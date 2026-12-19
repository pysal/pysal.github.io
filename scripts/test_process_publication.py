"""Offline tests: python -m unittest discover scripts"""

import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import process_publication as pp  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
KNOWN = pp.package_names(os.path.join(ROOT, pp.PACKAGES))
with open(os.path.join(ROOT, pp.LIST), encoding="utf-8") as fh:
    LIST = fh.read()
QUOTE = "Local clusters were found with esda from the PySAL library."


def body(link="10.1234/new.1", evidence=QUOTE, packages="esda", figure="_No response_"):
    return (f"### DOI or link\n\n{link}\n\n### Where does the paper say it used PySAL?\n\n{evidence}\n\n"
            f"### Which packages does the paper name?\n\n{packages}\n\n"
            f"### Are you an author of this paper?\n\nYes\n\n"
            f"### A figure for the gallery (optional)\n\n{figure}\n\n"
            "### Before you submit\n\n- [x] The paper is published, not a preprint or thesis.\n")


def paper(**kw):
    base = dict(title="A brand new paper about somewhere", authors="Doe et al.", journal="Cities",
                date="2025-03-04", doi="10.1234/new.1", kind="journal-article", source="Crossref")
    return pp.Paper(**{**base, **kw})


def run(p=None, text="", pulls=(), issue=7, accepted=False, **form):
    p = p or paper()
    if text:
        p.pmcid, p.open_text = p.pmcid or "PMC1", True
    with mock.patch.object(pp, "look_up", return_value=(p, [p.doi])), \
            mock.patch.object(pp, "full_text", return_value=text):
        return pp.process(pp.parse_form(body(**form), KNOWN), LIST, list(pulls), KNOWN, issue, accepted)


class Form(unittest.TestCase):
    def test_headings_match_the_issue_form(self):
        with open(os.path.join(ROOT, ".github/ISSUE_TEMPLATE/publication.yml"), encoding="utf-8") as fh:
            form = fh.read()
        for h in (pp.LINK, pp.EVIDENCE, pp.PKGS, pp.AUTHOR, pp.FIGURE, pp.PLACEHOLDER):
            self.assertIn(h, form)

    def test_fields(self):
        f = pp.parse_form(body(packages='Only "PySAL", no specific package, esda, libpysal').replace("\n", "\r\n"), KNOWN)
        self.assertEqual((f.link, f.evidence, f.packages, f.author, f.figure),
                         ("10.1234/new.1", QUOTE, ["esda", "libpysal"], "Yes", ""))

    def test_a_heading_inside_the_quote_is_not_a_field(self):
        f = pp.parse_form(body(evidence=QUOTE + "\n### Methods\nMore text."), KNOWN)
        self.assertIn("More text.", f.evidence)

    def test_links_in_a_quote_are_reduced_to_their_text(self):
        for pasted, quote in {
            "in [PySAL](https://pysal.org)’s spopt [Rey & Anselin, 2007](https://doi.org/10.52324/001c.8285)"
            "[Feng et al., 2022](https://doi.org/10.21105/joss.03330).":
                "in PySAL’s spopt [Rey & Anselin, 2007][Feng et al., 2022].",
            "with esda [12](#ref-12) [A, 2003](https://doi.org/10.1016/S0166-0462(03)00002-4), and":
                "with esda [12] [A, 2003], and",
            "PySAL ![logo](https://x.org/a.png 'x') [n=4](see text) f[0](x)":
                "PySAL ![logo](https://x.org/a.png 'x') [n=4](see text) f[0](x)",
            'PySAL ![logo](https://x.org/a.png "x")was used': "PySAL was used",
        }.items():
            self.assertEqual(pp.clean_quote(pasted), quote)

    def test_dois(self):
        for link, doi in {
            "10.1234/abc.5": "10.1234/abc.5",
            "doi:10.1234/abc.5.": "10.1234/abc.5",
            "https://doi.org/10.1234/ABC": "10.1234/ABC",
            "https://doi.org/10.1016%2Fj.x.2020.1": "10.1016/j.x.2020.1",
            "https://x.org/article?id=10.1371/journal.pone.1": "10.1371/journal.pone.1",
            "https://x.com/doi/full/10.1080/1.2?src=y#z": "10.1080/1.2",
            "10.1016/S0166-0462(03)00002-4": "10.1016/S0166-0462(03)00002-4",
            "(see 10.1234/abc)": "10.1234/abc",
            "[10.1234/abc](https://doi.org/10.1234/abc)": "10.1234/abc",
        }.items():
            self.assertEqual(pp.find_dois(link)[0], doi, link)
        self.assertEqual(pp.find_dois("https://example.com/paper"), [])


class Dates(unittest.TestCase):
    def date(self, parts, created=(2021, 1, 6)):
        p = pp.from_csl({"published": {"date-parts": [list(parts)]},
                         "created": {"date-parts": [list(created)]}}, "Crossref")
        return p.date, p.guessed_day

    def test_missing_parts_come_from_the_registration_date(self):
        self.assertEqual(self.date((2021, 3, 9)), ("2021-03-09", False))
        self.assertEqual(self.date((2021,)), ("2021-01-06", True))
        self.assertEqual(self.date((2021, 1)), ("2021-01-06", True))
        self.assertEqual(self.date((2021, 5)), ("2021-05-01", True))
        self.assertEqual(self.date((2019,)), ("2019-01-01", True))


class Checks(unittest.TestCase):
    def bad(self, r, words):
        self.assertTrue(any(words in b for b in r.bad), r.bad)
        self.assertEqual(r.entry, "")

    def test_passes_when_the_quote_is_in_the_text(self):
        r = run(text="Methods. Local clusters were found with esda from the PySAL library. End.")
        self.assertEqual((r.bad, r.look), ([], []))
        self.assertNotIn("#", r.entry)

    def test_unconfirmed_quote_is_on_the_checklist(self):
        r = run()
        self.assertEqual(r.bad, [])
        self.assertNotIn("#", r.entry)
        self.assertIn("- [ ] The quote below is in the paper.", pp.pr_report(r, pp.Form(evidence=QUOTE), 7))

    def test_duplicates(self):
        e = pp.listed(LIST)[0]
        self.bad(run(paper(doi=e["doi"].upper())), "already on the list")
        self.bad(run(paper(title=e["title"].upper() + ".")), "already on the list")
        pmc = next(x for x in pp.listed(LIST) if x["pmcid"])
        self.bad(run(paper(pmcid=pmc["pmcid"])), "already on the list")

    def test_duplicate_of_an_open_suggestion(self):
        pr = {"number": 9, "head": {"ref": "publications/issue-3"}, "body": pp.marker(paper())}
        self.bad(run(pulls=[pr]), "#9")
        self.assertEqual(run(pulls=[pr], issue=3).bad, [])  # its own pull request

    def test_unpublished(self):
        self.bad(run(paper(kind="posted-content", published_as="10.1/x")), "10.1/x")
        self.bad(run(paper(doi="10.2139/ssrn.123")), "preprint")
        self.bad(run(paper(kind="dissertation")), "thesis")
        self.bad(run(paper(kind="dataset")), "dataset")
        self.bad(run(paper(retracted=True)), "retracted")
        self.bad(run(paper(journal="")), "journal")

    def test_evidence(self):
        self.bad(run(evidence=pp.PLACEHOLDER), "no sentence")
        self.bad(run(evidence="PySAL"), "too short")
        self.bad(run(evidence="We measured access and segregation in every city."), "doesn't name")
        self.bad(run(evidence="Following Tobler, near things are more related."), "doesn't name")
        self.bad(run(text="A paper about something else."), "doesn't mention")
        self.assertIn("namesake", run(evidence="Models were fitted using spreg in Stata.").look[0])
        self.assertIn("exact wording", run(text="We used PySAL.").look[0])

    def test_a_maintainer_can_accept_the_quote(self):
        plain = "We measured access and segregation in every city."
        for text in ("", "A paper about something else."):
            r = run(evidence=plain, text=text)
            self.assertIn(f"`{pp.ACCEPTED}`", pp.issue_report(r))
            r = run(evidence=plain, text=text, accepted=True)
            self.assertEqual(r.bad, [])
            self.assertTrue(r.entry)
            self.assertIn("a maintainer accepted it", r.look[0])
        self.assertTrue(run(text="Something else entirely.", accepted=True).entry)

    def test_accepting_the_quote_skips_nothing_else(self):
        e = pp.listed(LIST)[0]
        for kw in (dict(p=paper(doi=e["doi"])), dict(p=paper(kind="posted-content")),
                   dict(p=paper(retracted=True)), dict(evidence=pp.PLACEHOLDER), dict(evidence="PySAL")):
            r = run(accepted=True, **kw)
            self.assertTrue(r.bad)
            self.assertEqual(r.entry, "")
            self.assertNotIn(pp.ACCEPTED, pp.issue_report(r))

    def test_the_workflow_uses_the_same_label(self):
        with open(os.path.join(ROOT, ".github/workflows/publication.yml"), encoding="utf-8") as fh:
            self.assertIn(f"github.event.label.name == '{pp.ACCEPTED}'", fh.read())

    def test_package_not_in_the_text_is_dropped(self):
        r = run(text=QUOTE, packages="esda, spopt")
        self.assertIn("packages: [esda]", r.entry)


class Output(unittest.TestCase):
    def test_entries_stay_newest_first(self):
        for date in ("2030-01-01", "2020-06-15", "1990-01-01"):
            out = pp.insert(LIST, pp.render(paper(date=date), pp.Form(evidence=QUOTE)), date)
            dates = [e["date"] for e in pp.listed(out)]
            self.assertEqual(len(dates), len(pp.listed(LIST)) + 1)
            self.assertEqual(dates, sorted(dates, reverse=True))
            self.assertEqual(out.replace(pp.render(paper(date=date), pp.Form(evidence=QUOTE)), ""), LIST)

    def test_hostile_text_stays_text(self):
        evil = 'PySAL "x"\n  - title: injected\n@pysal/all ```\n<!-- --> \u202e${{ secrets.X }} end of it'
        r = run(paper(title=evil), evidence=evil)
        self.assertEqual(len(pp.listed("papers:\n" + r.entry)), 1)
        self.assertEqual(len(r.entry.splitlines()), 7)
        report = pp.issue_report(r)
        self.assertNotIn("@pysal", report)
        self.assertNotIn("<!--", report)
        full = pp.pr_report(r, pp.parse_form(body(evidence=evil), KNOWN), 7)
        self.assertRegex(full, r"(?s)````text\n.*```.*\n````")

    def test_step_output_is_one_line(self):
        import tempfile
        with tempfile.NamedTemporaryFile("r") as fh, mock.patch.dict(os.environ, GITHUB_OUTPUT=fh.name):
            pp.write_output(title="a\nstatus=ok")
            self.assertEqual(fh.read(), "title=a status=ok\n")

    def test_the_list_is_parsed_whole(self):
        self.assertEqual(len(pp.listed(LIST)), len(re.findall(r"^    evidence:", LIST, re.M)))


if __name__ == "__main__":
    unittest.main()
