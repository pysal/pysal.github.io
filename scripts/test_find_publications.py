"""Offline tests: python -m unittest discover scripts"""

import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import find_publications as fp  # noqa: E402
import process_publication as pp  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
KNOWN = pp.package_names(os.path.join(ROOT, pp.PACKAGES))
USE = "Local Moran statistics were computed with the esda package of PySAL."
FILLER = "This sentence says nothing at all about software. " * 400


def paper(**kw):
    return pp.Paper(**{**dict(title="A new paper on clusters", authors="Doe et al.", journal="Cities",
                              date="2026-03-04", doi="10.1234/new.1", kind="journal-article", source="Crossref"), **kw})


def judge(text="", p=None, listed=(), **item):
    p = paper() if p is None else p
    with mock.patch.object(fp, "identify", return_value=p or None), mock.patch.object(fp, "page", return_value=(text, "")):
        return fp.judge({"title": "A new paper on clusters", "url": "https://x.org/1", **item}, list(listed), KNOWN, [])


class Sentences(unittest.TestCase):
    def test_use_is_told_from_mention(self):
        for s in (USE, "We used PySAL for all weights.", "Spatial lag models were estimated in Python using spreg.",
                  "Analyses were conducted in the Python Spatial Analysis Library.",
                  "The environment comprised Python 3.13 with libpysal 4.14.1 and esda 2.9.0."):
            self.assertEqual(fp.mentions(s), ([s], []), s)
        for s in ("Packages such as PySAL are widely used.", "Future work could use PySAL for this.",
                  "PySAL is a library for spatial analysis."):
            self.assertEqual(fp.mentions(s), ([], [s]), s)

    def test_references_and_namesakes_are_ignored(self):
        for s in ("Rey, S.J. and Anselin, L. PySAL: A Python library of spatial analytical methods, 2007.",
                  "The PySAL ecosystem: Philosophy and implementation.",
                  "PySAL and friends. https://doi.org/10.1007/978-3-642-03647-7_11", "We estimated spreg in Stata 17 and R.",
                  "Tobler stated the first law of geography.", "We measured segregation and inequality."):
            self.assertEqual(fp.mentions(s), ([], []), s)

    def test_a_sentence_about_use_is_never_dropped(self):
        s = "All processing was carried out with PySAL, and is archived at https://doi.org/10.5281/zenodo.1."
        self.assertEqual(fp.mentions(s), ([], [s]))

    def test_abbreviations_do_not_end_a_sentence(self):
        s = "As in Rey et al. (2010), Fig. A shows clusters found using PySAL."
        self.assertEqual(fp.sentences(s + " Next one."), [s, "Next one."])

    def test_the_reference_list_is_cut(self):
        self.assertNotIn("PySAL", fp.body("Text.\n" * 50 + "\nReferences\n\nPySAL used here."))

    def test_packages(self):
        self.assertEqual(fp.packages(["We used esda and libpysal to access the data."], KNOWN), ["esda", "libpysal"])
        self.assertEqual(fp.packages(["We used the access package and pysal.inequality."], KNOWN), ["access", "inequality"])


class Judge(unittest.TestCase):
    def test_verdicts(self):
        r = judge(FILLER + USE)
        self.assertEqual((r["verdict"], r["use"], r["evidence"], r["packages"]), ("ready", True, USE, ["esda"]))
        self.assertEqual(judge(FILLER)["verdict"], "skip")
        self.assertEqual(judge(FILLER + "PySAL is a well known library.")["verdict"], "unclear")
        self.assertEqual(judge("")["verdict"], "check")
        r = judge("", snippet=f"… {USE.replace('PySAL', '*PySAL*')} … ")
        self.assertEqual((r["verdict"], r["use"], r["evidence"]), ("unclear", False, USE))
        self.assertEqual(judge(FILLER + USE, p=False)["verdict"], "check")

    def test_skipped(self):
        self.assertEqual(judge(FILLER + USE, url="https://arxiv.org/abs/1")["why"], "a preprint")
        self.assertIn("preprint", judge(FILLER + USE, p=paper(kind="posted-content"))["why"])
        e = {"title": "Other", "doi": "10.1234/NEW.1", "pmcid": ""}
        self.assertIn("already on the list", judge(FILLER + USE, listed=[e])["why"])
        e = {"title": "A New Paper on Clusters and More", "doi": "", "pmcid": ""}
        self.assertEqual(judge(FILLER + USE, listed=[e], title="A new paper on …")["why"], "already listed")

    def test_titles(self):
        full = "Spatial inequality in Turkey: new evidence"
        for a, same in (("Spatial inequality", False), ("Spatial inequality in …", True), (full.upper(), True),
                        ("Spatial Inequality in Turkey", True), ("Spatial inequality in Türkiye", False)):
            self.assertEqual(fp.same(a, full), same, a)

    def test_private_addresses_are_not_fetched(self):
        for u in ("http://127.0.0.1/x", "http://localhost/", "file:///etc/passwd", "http://10.0.0.1/", "https://u@example.org/"):
            self.assertFalse(fp.public(u), u)


class AddAndRecord(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.list = os.path.join(self.dir.name, "list.yaml")
        with open(os.path.join(ROOT, pp.LIST), encoding="utf-8") as a, open(self.list, "w", encoding="utf-8") as b:
            b.write(a.read())

    def path(self, name, data=None):
        p = os.path.join(self.dir.name, name)
        if data is not None:
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
        return p

    def step(self, f, **kw):
        with mock.patch.object(pp, "LIST", self.list), mock.patch.object(pp, "PACKAGES", os.path.join(ROOT, pp.PACKAGES)), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            return f(argparse.Namespace(**kw)), err.getvalue()

    def test_add(self):
        good = judge(FILLER + USE)
        off = {**good, "use": False, "paper": {**good["paper"], "doi": "10.1234/off", "title": "Off"}}
        bad = {**good, "evidence": "Nothing here.", "paper": {**good["paper"], "doi": "10.1234/bad", "title": "Bad"}}
        with open(self.list, encoding="utf-8") as fh:
            before = len(pp.listed(fh.read()))
        code, err = self.step(fp.add, results=self.path("results.json", [good, off, bad, good]))
        self.assertEqual(code, 1)
        self.assertIn("added 1, refused 2", err)  # one without PySAL, one twice
        with open(self.list, encoding="utf-8") as fh:
            self.assertEqual(len(pp.listed(fh.read())), before + 1)
        with open(self.path("pr.md"), encoding="utf-8") as fh:
            self.assertIn("- [ ] [A new paper on clusters](https://doi.org/10.1234/new.1)", fh.read())

    def test_record_lists_each_paper_once(self):
        results = self.path("results.json", [judge(FILLER + USE), judge("", title="Closed paper"),
                                             {**judge(""), "title": "Failed", "verdict": "retry"}])
        for _ in range(2):
            self.step(fp.record, results=results, seen=self.path("seen.json"), checklist=self.path("check.md"))
        with open(self.path("seen.json"), encoding="utf-8") as fh:
            self.assertEqual({p["title"]: p["state"] for p in json.load(fh)["papers"].values()},
                             {"A new paper on clusters": "added", "Closed paper": "to check"})
        with open(self.path("check.md"), encoding="utf-8") as fh:
            self.assertEqual(fh.read().count("- [ ]"), 1)


if __name__ == "__main__":
    unittest.main()
