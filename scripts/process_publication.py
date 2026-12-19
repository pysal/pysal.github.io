#!/usr/bin/env python3
"""
process_publication.py — check a suggested publication and add it to the list.

Reads an issue made with .github/ISSUE_TEMPLATE/publication.yml and

1. finds the paper from its DOI or PubMed Central link (Crossref, then
   doi.org, then Europe PMC);
2. checks that it is not listed already, nor in another open suggestion PR;
3. checks that it is a published paper: no preprint, thesis or retraction;
4. checks that the quoted sentence names PySAL, and looks for the sentence in
   the full text if PubMed Central has it;
5. if nothing is wrong, adds an entry to data/publications.yaml.

It never decides that a paper belongs on the list. It writes a report, and
.github/workflows/publication.yml opens a pull request for a maintainer.

Everything in the issue is untrusted: it is only ever matched, escaped and
quoted. No address taken from the issue is fetched, only fixed services
queried with the DOI or PMC number found in it.

Stdlib only, like generate_news.py. Set GH_TOKEN for --issue.

Usage:
    python scripts/process_publication.py --issue 123             # report only
    python scripts/process_publication.py --issue 123 --write     # add the entry
    python scripts/process_publication.py --doi 10.1234/abc \\
        --evidence "We used esda from PySAL." --packages esda

Exit status: 0 the paper passed, 1 it has problems, 2 a service failed, so the
check should be run again.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import difflib
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

REPO = "pysal/pysal.github.io"
LIST = "data/publications.yaml"
PACKAGES = "data/packages.yaml"
BRANCH = "publications/issue-"  # matches .github/workflows/publication.yml

UA = "publication-checker/1.0"
TIMEOUT = 30
MAX_BYTES = 40_000_000

# Form headings (the `label:` of each field in publication.yml).
LINK = "DOI or link"
EVIDENCE = "Where does the paper say it used PySAL?"
PKGS = "Which packages does the paper name?"
AUTHOR = "Are you an author of this paper?"
FIGURE = "A figure for the gallery (optional)"
# A maintainer adds this label to an issue to accept a quote that doesn't name
# PySAL. Submitters can't: labels need triage rights on the repository.
ACCEPTED = "quote accepted"
PLACEHOLDER = "Local Moran's I was computed with the esda package from PySAL."

# Package names that are also everyday words, or other people's names, say
# nothing on their own. The second set has namesakes outside PySAL: Stata's
# and R's spreg, the MGWR desktop application, ESDA the acronym.
COMMON_WORDS = {"access", "inequality", "segregation", "spaghetti", "giddy", "tobler"}
NAMESAKES = {"esda", "mgwr", "spreg"}

PUBLISHED = {
    "journal-article", "proceedings-article", "book-chapter", "book",
    "monograph", "edited-book", "reference-entry",
    # the same, as doi.org (CSL) names them
    "article-journal", "paper-conference", "chapter", "entry-encyclopedia",
}
KINDS = {"posted-content": "a preprint", "dissertation": "a thesis", "thesis": "a thesis"}
PREPRINT_DOI = re.compile(
    r"10\.(48550/arxiv|2139/ssrn|1101/|64898/|21203/rs|20944/preprints|31235/osf|31219/osf"
    r"|31223/|31234/osf|22541/|36227/techrxiv|26434/chemrxiv)", re.I)


class ServiceError(Exception):
    """A service we depend on did not give a usable answer."""


# --------------------------------------------------------------------------- http


def fetch(url: str, accept: str = "application/json", token: str | None = None) -> bytes | None:
    """The response body, or None for 404. Retries, then raises ServiceError."""
    headers = {"User-Agent": UA, "Accept": accept}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    why = ""
    for attempt in range(3):
        if attempt:
            time.sleep(3 * attempt)
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=TIMEOUT
            ) as resp:
                data = resp.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ServiceError(f"{url}: response too large")
            return data
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return None
            why = f"HTTP {e.code}"
            if e.code < 500 and e.code not in (408, 429):
                break
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            why = str(e)
    raise ServiceError(f"{urllib.parse.urlsplit(url).netloc}: {why}")


def fetch_json(url: str, **kw):
    data = fetch(url, **kw)
    if data is None:
        return None
    try:
        return json.loads(data)
    except ValueError as e:
        raise ServiceError(f"{urllib.parse.urlsplit(url).netloc}: not JSON") from e


# --------------------------------------------------------------------------- text


def clean(s: str) -> str:
    """One line of plain text: no tags, entities, control or invisible characters."""
    s = html.unescape(re.sub(r"</?[A-Za-z][^<>]*>", "", s or ""))
    s = re.sub(r"\s+", " ", s)
    return "".join(c for c in s if unicodedata.category(c) not in ("Cc", "Cf")).strip()


def squash(s: str) -> str:
    """Letters and digits only, to compare text despite quotes, dashes and accents."""
    s = unicodedata.normalize("NFKD", s).lower()
    return "".join(c for c in s if c.isalnum())


def md(s: str) -> str:
    """Escape text for Markdown, so that it cannot link, format or notify."""
    s = html.escape(clean(s), quote=False).replace("@", "&#64;")
    s = re.sub(r"([\\`*_{}\[\]()#+!|~])", r"\\\1", s)
    return s.replace("://", "&#58;//").replace("www.", "www&#46;")


def block(s: str) -> str:
    """Text in a code block that it cannot close. Mentions there notify nobody."""
    runs = [len(m) for m in re.findall(r"`+", s)]
    fence = "`" * max(3, max(runs, default=0) + 1)
    return f"{fence}text\n{s}\n{fence}"


def names(word: str, text: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", text, re.I) is not None


# --------------------------------------------------------------------------- form


@dataclasses.dataclass
class Form:
    link: str = ""
    evidence: str = ""
    packages: list[str] = dataclasses.field(default_factory=list)
    author: str = ""
    figure: str = ""


def parse_form(body: str, known: list[str]) -> Form:
    """Split an issue body on the form's own headings only."""
    heads = "|".join(re.escape(h) for h in (LINK, EVIDENCE, PKGS, AUTHOR, FIGURE, "Before you submit"))
    parts = re.split(rf"^### ({heads})[ \t]*$", (body or "").replace("\r\n", "\n"), flags=re.M)
    got: dict[str, str] = {}
    for head, text in zip(parts[1::2], parts[2::2]):
        text = text.strip()
        got.setdefault(head, "" if text == "_No response_" else text)
    chosen = {p.strip() for p in got.get(PKGS, "").split(",")}
    return Form(
        link=got.get(LINK, ""),
        evidence=clean_quote(got.get(EVIDENCE, "")),
        packages=[p for p in known if p in chosen],
        author=got.get(AUTHOR, ""),
        figure=got.get(FIGURE, ""),
    )


def clean_quote(s: str) -> str:
    """A pasted sentence, without Markdown quoting, links or wrapping quotation marks."""
    s = re.sub(r"^\s*>\s?", "", s, flags=re.M)
    # Copying from a web page brings links along. Keep their text, and keep the
    # brackets of citations such as [Rey & Anselin, 2007] or [12].
    s = re.sub(r"(!?)\[([^\[\]]*)\]\(\s*(?:https?://|#)(?:[^\s()]|\([^\s()]*\))*(?:\s+\"[^\"]*\")?\s*\)",
               lambda m: "" if m[1] else f"[{m[2]}]" if re.search(r"\d", m[2]) else m[2], s)
    s = clean(s)
    for a, b in ('""', "“”", "''", "‘’"):
        if len(s) > 1 and s[0] == a and s[-1] == b and a not in s[1:-1] and b not in s[1:-1]:
            s = s[1:-1].strip()
    return s


def find_dois(link: str) -> list[str]:
    """DOIs in what was typed, which may be a bare DOI or a publisher's address."""
    out: list[str] = []
    for tok in re.split(r"[\s<>\"]+", urllib.parse.unquote(link)):
        m = re.search(r"10\.\d{4,9}/\S+", tok.split("](")[0])
        if not m:
            continue
        d = m.group(0)
        if "://" in tok:
            d = re.split(r"[?#]", d)[0]
        d = d.rstrip(".,;:'*")
        while d and d[-1] in ")]" and d.count(d[-1]) > d.count({")": "(", "]": "["}[d[-1]]):
            d = d[:-1].rstrip(".,;:'*")
        if d.lower() not in [x.lower() for x in out]:
            out.append(d)
    return out


# --------------------------------------------------------------------------- list


def package_names(path: str) -> list[str]:
    with open(path, encoding="utf-8") as fh:
        return sorted(re.findall(r"^  - name: ([\w-]+)\s*$", fh.read(), re.M))


def listed(text: str) -> list[dict]:
    """The title, DOI and PMC number of every entry (the fields used here)."""
    out = []
    for chunk in re.split(r"^  - (?=title:)", text, flags=re.M)[1:]:
        e = {}
        for key in ("title", "doi", "pmcid", "date"):
            m = re.search(rf"^ *{key}: *(.+?) *$", chunk, re.M)
            v = m.group(1) if m else ""
            e[key] = json.loads(v) if v.startswith('"') else v
        out.append(e)
    return out


def render(paper: Paper, form: Form) -> str:
    q = lambda s: json.dumps(s, ensure_ascii=False)  # a JSON string is a YAML string
    lines = [
        f"  - title: {q(paper.title)}",
        f"    authors: {q(paper.authors)}",
        f"    journal: {q(paper.journal)}",
        f"    date: {paper.date}",
    ]
    if paper.doi:
        lines.append(f"    doi: {q(paper.doi)}")
    if paper.pmcid:
        lines.append(f"    pmcid: {paper.pmcid}")
    lines.append(f"    packages: [{', '.join(form.packages)}]")
    lines.append(f"    evidence: {q(form.evidence)}")
    return "\n".join(lines) + "\n"


def insert(text: str, entry: str, date: str) -> str:
    """Put the entry before the first one that is not newer, as the list is newest first."""
    at = len(text)
    if not text.endswith("\n"):
        text += "\n"
        at += 1
    for m in re.finditer(r"^  - title:", text, re.M):
        d = re.search(r"^    date: *(\S+)", text[m.start():], re.M)
        if d and d.group(1) <= date:
            at = m.start()
            break
    return text[:at] + entry + text[at:]


# -------------------------------------------------------------------------- paper


@dataclasses.dataclass
class Paper:
    title: str = ""
    authors: str = ""
    journal: str = ""
    date: str = ""
    doi: str = ""
    pmcid: str = ""
    kind: str = ""
    source: str = ""
    published_as: str = ""
    retracted: bool = False
    guessed_day: bool = False
    open_text: bool = False


def cite(authors: list[dict]) -> str:
    fam = [clean(a.get("family") or a.get("literal") or a.get("name") or "") for a in authors or []]
    fam = [f for f in fam if f]
    if len(fam) > 2:
        return f"{fam[0]} et al."
    return " & ".join(fam)


def journal_name(s: str) -> str:
    s = clean(s)
    return "PLOS One" if s.lower() == "plos one" else s  # as the list writes it


def iso(parts) -> tuple[str, bool]:
    """A full date from [year, month, day], and whether part of it was missing."""
    try:
        p = [int(x) for x in parts["date-parts"][0] if x]
        full = (p + [1, 1])[:3] if len(p) < 3 else p[:3]
        return dt.date(*full).isoformat(), len(p) < 3
    except (KeyError, IndexError, TypeError, ValueError):
        return "", False


def from_csl(m: dict, source: str) -> Paper:
    first = lambda v: (v[0] if v else "") if isinstance(v, list) else (v or "")
    title, sub = clean(first(m.get("title"))).rstrip(","), clean(first(m.get("subtitle")))
    if sub and squash(sub) not in squash(title):
        title = f"{title.rstrip(':')}: {sub}"
    today = dt.date.today().isoformat()
    date, guessed = "", False
    for key in ("published", "published-online", "issued", "created"):
        date, guessed = iso(m.get(key))
        if date and date <= today:
            break
    if guessed:  # the day the DOI was registered is closer than the first of the month
        made = iso(m.get("created"))[0]
        n = 7 if len(m[key]["date-parts"][0]) > 1 else 4
        if made[:n] == date[:n]:
            date = made
    rel = (m.get("relation") or {}).get("is-preprint-of") or []
    return Paper(
        title=title,
        authors=cite(m.get("author")),
        journal=journal_name(first(m.get("container-title"))),
        date=date,
        doi=m.get("DOI", ""),
        kind=m.get("type", ""),
        source=source,
        published_as=next((r.get("id", "") for r in rel if r.get("id-type") == "doi"), ""),
        retracted=any(u.get("type") in ("retraction", "withdrawal", "removal")
                      for u in m.get("updated-by") or []) or title.upper().startswith("RETRACTED"),
        guessed_day=guessed,
    )


def by_doi(doi: str) -> Paper | None:
    path = urllib.parse.quote(doi, safe="/")
    d = fetch_json(f"https://api.crossref.org/works/{path}")
    if d:
        return from_csl(d["message"], "Crossref")
    d = fetch_json(f"https://doi.org/{path}", accept="application/vnd.citationstyles.csl+json")
    return from_csl(d, "doi.org") if d else None


def europepmc(query: str) -> dict | None:
    q = urllib.parse.urlencode({"query": query, "format": "json", "resultType": "core", "pageSize": 5})
    d = fetch_json(f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?{q}") or {}
    hits = (d.get("resultList") or {}).get("result") or []
    return next((h for h in hits if h.get("pmcid")), hits[0] if hits else None)


def from_epmc(h: dict) -> Paper:
    info = h.get("journalInfo") or {}
    authors = (h.get("authorList") or {}).get("author") or []
    return Paper(
        title=clean(h.get("title", "")).rstrip("."),
        authors=cite([{"family": a.get("lastName") or a.get("collectiveName")} for a in authors]),
        journal=journal_name((info.get("journal") or {}).get("title", "")),
        date=h.get("firstPublicationDate", ""),
        pmcid=h.get("pmcid", ""),
        kind="posted-content" if h.get("source") == "PPR" else "journal-article",
        source="Europe PMC",
    )


def look_up(link: str) -> tuple[Paper | None, list[str]]:
    """The paper, and the DOIs or PMC numbers tried."""
    dois = find_dois(link)
    pmc = re.search(r"PMC\d{4,9}", link, re.I)
    hit, paper, tried = None, None, []
    if dois:
        doi = dois[0]
        # Publishers' addresses carry suffixes that are not part of the DOI.
        bare = re.sub(r"(/(full|abstract|pdf|epub|html|meta|fulltext)|\.pdf|\.full|\.abstract)+$", "", doi)
        for d in dict.fromkeys([doi, bare]):
            tried.append(d)
            paper = by_doi(d)
            if paper:
                paper.doi = paper.doi or d
                break
        if paper:
            hit = europepmc(f'DOI:"{paper.doi}"')
            if hit and (hit.get("doi") or "").lower() != paper.doi.lower():
                hit = None
    elif pmc:
        tried.append(pmc.group(0).upper())
        hit = europepmc(f"PMCID:{tried[0]}")
        if hit and hit.get("pmcid") == tried[0]:
            paper = by_doi(hit["doi"]) if hit.get("doi") else None
            if paper:
                paper.doi = paper.doi or hit["doi"]
            paper = paper or from_epmc(hit)
        else:
            hit = None
    if paper and hit:
        paper.pmcid = hit.get("pmcid") or ""
        paper.open_text = bool(paper.pmcid)
        if paper.guessed_day and hit.get("firstPublicationDate"):
            paper.date, paper.guessed_day = hit["firstPublicationDate"], False
        types = (hit.get("pubTypeList") or {}).get("pubType") or []
        paper.retracted |= any("retracted publication" in t.lower() for t in types)
    return paper, tried


def full_text(pmcid: str) -> str:
    """Plain text from PubMed Central or Europe PMC; empty when neither has it."""
    number = pmcid.removeprefix("PMC")
    for url in (
        f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id={number}",
        f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML",
    ):
        try:
            data = fetch(url, accept="application/xml")
        except ServiceError as e:
            # Not worth failing for: the quote is then left for a person to check.
            print(f"full text not checked: {e}", file=sys.stderr)
            continue
        text = (data or b"").decode("utf-8", "replace")
        if "<body" not in text:  # only the abstract may be shared
            continue
        # A reference list that cites PySAL does not show that it was used.
        text = re.sub(r"<ref-list\b.*?</ref-list>", " ", text, flags=re.S)
        return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", text)))
    return ""


# ------------------------------------------------------------------------- checks


@dataclasses.dataclass
class Result:
    good: list[str] = dataclasses.field(default_factory=list)
    look: list[str] = dataclasses.field(default_factory=list)  # for the maintainer
    bad: list[str] = dataclasses.field(default_factory=list)  # stops the entry
    paper: Paper | None = None
    entry: str = ""
    can_accept: bool = False  # only the quote's wording is in the way


def check_duplicate(r: Result, entries: list[dict], pulls: list[dict], issue: int | None) -> None:
    p = r.paper
    for e in entries:
        if (p.doi and e["doi"].lower() == p.doi.lower()) or (p.pmcid and e["pmcid"] == p.pmcid):
            r.bad.append(f"It is already on the list, as “{md(e['title'])}”.")
            return
        if squash(e["title"]) == squash(p.title):
            r.bad.append("A paper with this title is already on the list, under "
                         f"{md(e['doi'] or e['pmcid'])}.")
            return
    for pr in pulls:
        ref = (pr.get("head") or {}).get("ref", "")
        if ref.startswith(BRANCH) and ref != f"{BRANCH}{issue}" and \
                marker(p) in (pr.get("body") or ""):
            r.bad.append(f"It has already been suggested, and is waiting for review in #{pr['number']}.")
            return
    r.good.append("It is not on the list yet.")
    near = max(entries, default=None,
               key=lambda e: difflib.SequenceMatcher(None, squash(e["title"]), squash(p.title)).ratio())
    if near and difflib.SequenceMatcher(None, squash(near["title"]), squash(p.title)).ratio() > 0.85:
        r.look.append(f"It is a different paper from “{md(near['title'])}”, which is on the list.")


def check_published(r: Result) -> None:
    p = r.paper
    missing = [k for k in ("title", "authors", "journal", "date") if not getattr(p, k)]
    if p.retracted:
        r.bad.append("It has been retracted or withdrawn.")
    preprint = p.kind == "posted-content" or PREPRINT_DOI.match(p.doi or "")
    if preprint or p.kind not in PUBLISHED:
        what = "a preprint" if preprint else KINDS.get(p.kind, f"“{md(p.kind or 'unknown')}”, not a paper")
        more = f" The published version seems to be {md(p.published_as)}, so please give that DOI." \
            if p.published_as else " If it has since been published, please give the published paper's DOI."
        r.bad.append(f"{p.source} lists it as {what}. We only list published papers.{more}")
        return
    if missing:
        r.bad.append(f"{p.source} has no {' or '.join(missing)} for it, so it has to be added by hand.")
        return
    r.good.append(f"{p.source} lists it as published, in {md(p.journal)}.")
    if p.source == "doi.org":
        r.look.append("It is a published paper, not a dataset or report. (Its DOI is not from Crossref.)")
    if p.guessed_day:
        r.look.append(f"The publication date is close enough. ({p.date} is an estimate, as {p.source} has no exact date.)")


def check_evidence(r: Result, form: Form, text: str, known: list[str], accepted: bool = False) -> None:
    """Judge the quote, and the packages chosen. `accepted`: a maintainer vouches for the quote."""
    ev = form.evidence
    if not ev or squash(ev) == squash(PLACEHOLDER):
        r.bad.append("There is no sentence from the paper showing that it used PySAL.")
        return
    if len(ev) < 20 or len(ev.split()) < 4:
        r.bad.append("The quote is too short to show how PySAL was used. Please paste the whole sentence.")
        return
    if len(ev) > 2000:
        r.bad.append("The quote is very long. Please paste only the sentence or two that mention PySAL.")
        return

    in_quote = [k for k in known if names(k, ev)]
    pysal_quote, pysal_text = "pysal" in ev.lower(), "pysal" in text.lower()
    strong = [k for k in in_quote if k not in COMMON_WORDS | NAMESAKES]
    bits = [squash(b) for b in re.split(r"\.\.\.|…|\[\.+\]", ev)]
    bits = [b for b in bits if b]
    found = bool(text) and bool(bits) and all(b in squash(text) for b in bits)

    if not (pysal_quote or strong):
        if any(k in NAMESAKES for k in in_quote) or pysal_text:
            if not pysal_text:
                r.look.append("By " + ", ".join(k for k in in_quote if k in NAMESAKES) + " the paper means "
                              "the PySAL package, not a namesake such as Stata's spreg or the MGWR "
                              "desktop application.")
        elif accepted:
            r.look.append("The paper shows elsewhere that it used PySAL, or an author has "
                          "confirmed it. (The quote doesn't name PySAL, but a maintainer accepted it on the issue.)")
        else:
            r.bad.append("The quote doesn't name PySAL or one of its packages. "
                         "Please paste the sentence that does.")
            r.can_accept = True
            return

    if found:
        r.good.append("The quote is in the paper's open full text.")
    elif text and not accepted and not pysal_text and not any(
            names(k, text) for k in known if k not in COMMON_WORDS):
        r.bad.append("The paper's open full text doesn't mention PySAL outside its references, "
                     "and the quote isn't in it. Please check the quote and the DOI.")
        r.can_accept = True
        return
    elif text:
        r.look.append("The quote below matches the paper. (The script read the paper, but didn't find "
                      "this exact wording.)")
    else:
        r.look.append("The quote below is in the paper. (The script couldn't read the paper to check.)")

    for k in list(form.packages):
        if names(k, ev):
            continue
        if text and not names(k, text):
            form.packages.remove(k)
            r.look.append(f"Leaving out {k} is right. (It was chosen on the form, but the paper's text doesn't name it.)")
        elif text and k in COMMON_WORDS:
            r.look.append(f"The paper means the {k} package, not just the word.")
        elif not text:
            r.look.append(f"The paper names {k}. (It was chosen on the form, but isn't in the quote.)")
    unchosen = [k for k in in_quote if k not in form.packages and k not in COMMON_WORDS]
    if unchosen:
        r.look.append(f"Leaving out {', '.join(unchosen)} is right. (The quote names it, but it wasn't chosen on the form.)")


def marker(p: Paper) -> str:
    key = re.sub(r"[^\w./()-]", "_", (p.doi or p.pmcid).lower()).replace("--", "_")
    return f"<!-- publication: {key} -->"


def process(form: Form, text: str, pulls: list[dict], known: list[str],
            issue: int | None = None, accepted: bool = False) -> Result:
    r = Result()
    if not form.link:
        r.bad.append("There is no DOI or link. Was the issue made with the form?")
        return r
    r.paper, tried = look_up(form.link)
    if not r.paper:
        r.bad.append(f"No paper was found for {md(tried[0])}. Please check it for typos." if tried else
                     "The link has no DOI or PubMed Central number in it. Please give the paper's DOI.")
        return r
    if len(find_dois(form.link)) > 1:
        r.look.append("This is the paper that was meant. (More than one DOI was given, and the first was used.)")
    check_duplicate(r, listed(text), pulls, issue)
    check_published(r)
    if r.bad:
        return r
    check_evidence(r, form, full_text(r.paper.pmcid) if r.paper.open_text else "", known, accepted)
    if not r.bad:
        r.entry = render(r.paper, form)
    return r


# ------------------------------------------------------------------------ reports


def describe(p: Paper) -> str:
    url = "https://doi.org/" + urllib.parse.quote(p.doi, safe="/") if p.doi else \
        f"https://pmc.ncbi.nlm.nih.gov/articles/{p.pmcid}/"
    about = ", ".join(x for x in (md(p.authors), p.journal and f"*{md(p.journal)}*", p.date) if x)
    return f"**{md(p.title)}**\n{about}\n<{url}>"


def bullets(title: str, items: list[str]) -> list[str]:
    return [f"**{title}**", "", *[f"- {i}" for i in items], ""] if items else []


def issue_report(r: Result) -> str:
    """The comment left on the issue."""
    out = []
    if r.bad:
        out += ["Thanks for the suggestion! An automatic check found something to sort out "
                "before we can add this paper.", ""]
    else:
        out += ["Thanks for the suggestion! It passed the automatic checks, and a maintainer "
                "will review it before it is listed.", ""]
    if r.paper and r.paper.title:
        out += [describe(r.paper), ""]
    out += bullets("To sort out", r.bad)
    if r.bad:
        out += ["If you can fix this, edit the issue above and the check will run again. "
                "If you think the check is wrong, leave a comment and a maintainer will look.", ""]
    if r.can_accept:
        out += [f"Maintainers: if the quote is fine as it is, add the `{ACCEPTED}` label.", ""]
    return "\n".join(out).rstrip() + "\n"


def pr_report(r: Result, form: Form, issue: int | None) -> str:
    out = [f"Suggested in #{issue}.", ""] if issue else []
    out += [describe(r.paper), ""]
    todo = ["The paper used PySAL in its work, and doesn't only cite or mention it."] + r.look
    out += ["**To review**", "", "Open the paper with the link above, and tick each point that is true:", "",
            *[f"- [ ] {t}" for t in todo], "",
            "Then:", "",
            "- **All true?** Merge this pull request. That publishes the entry" +
            (f" and closes #{issue}." if issue else "."),
            f"- **Something to correct?** Edit `{LIST}` in this pull request, then merge.",
            "- **Doesn't belong on the list?** Close this pull request and say why on the issue.", ""]
    out += ["**Quote from the form**", "", block(form.evidence), ""]
    if form.author in ("Yes", "No"):
        out += [f"Suggested by an author of the paper: {form.author.lower()}.", ""]
    if form.figure:
        out += ["**Figure offered for the gallery**", "", block(form.figure[:1000]), ""]
    out += bullets("Already checked by the script", r.good)
    if issue:
        out += [f"Closes #{issue}", ""]
    return "\n".join(out + [marker(r.paper)]) + "\n"


def write_output(**values: str) -> None:
    """Step outputs for GitHub Actions. Values are kept to one line each."""
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            for k, v in values.items():
                fh.write(f"{k}={clean(v)}\n")


# --------------------------------------------------------------------------- main


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--issue", type=int, help="issue number to process")
    src.add_argument("--body-file", help="a file with the text of an issue")
    src.add_argument("--doi", help="a DOI or PMC link, with --evidence and --packages")
    ap.add_argument("--evidence", default="")
    ap.add_argument("--packages", nargs="*", default=[])
    ap.add_argument("--accept-quote", action="store_true",
                    help=f"accept a quote that doesn't name PySAL, like the {ACCEPTED!r} label")
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", REPO))
    ap.add_argument("--write", action="store_true", help=f"add the entry to {LIST}")
    ap.add_argument("--report-dir", help="write issue.md and pr.md here instead of printing")
    args = ap.parse_args(argv)

    known = package_names(PACKAGES)
    with open(LIST, encoding="utf-8") as fh:
        text = fh.read()
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    api = f"https://api.github.com/repos/{args.repo}"
    pulls: list[dict] = []
    accepted = args.accept_quote
    try:
        if args.issue:
            d = fetch_json(f"{api}/issues/{args.issue}", token=token)
            if not d or "pull_request" in d:
                ap.error(f"#{args.issue} is not an issue in {args.repo}")
            form = parse_form(d.get("body") or "", known)
            accepted |= any(x["name"] == ACCEPTED for x in d.get("labels") or [])
            page = 1
            while batch := fetch_json(f"{api}/pulls?state=open&per_page=100&page={page}", token=token):
                # Anyone can open one from a fork; only the workflow's own count.
                pulls += [p for p in batch
                          if ((p["head"].get("repo") or {}).get("full_name") or "") == args.repo]
                page += 1
        elif args.body_file:
            with open(args.body_file, encoding="utf-8") as fh:
                form = parse_form(fh.read(), known)
        else:
            unknown = set(args.packages) - set(known)
            if unknown:
                ap.error(f"not PySAL packages: {', '.join(sorted(unknown))}")
            form = Form(args.doi, clean_quote(args.evidence), sorted(args.packages))
        r = process(form, text, pulls, known, args.issue, accepted)
    except ServiceError as e:
        print(f"could not finish the check: {e}", file=sys.stderr)
        write_output(status="error")
        return 2

    if r.entry and args.write:
        with open(LIST, "w", encoding="utf-8") as fh:
            fh.write(insert(text, r.entry, r.paper.date))
    reports = {"issue.md": issue_report(r)}
    if r.entry:
        reports["pr.md"] = pr_report(r, form, args.issue)
    for name, body in reports.items():
        if args.report_dir:
            os.makedirs(args.report_dir, exist_ok=True)
            with open(os.path.join(args.report_dir, name), "w", encoding="utf-8") as fh:
                fh.write(body)
        else:
            print(f"===== {name}\n{body}")
    if r.entry and not args.report_dir:
        print(f"===== entry\n{r.entry}")
    title = r.paper.title if r.paper else ""
    write_output(status="problems" if r.bad else "ok",
                 title=title if len(title) <= 100 else title[:99].rstrip() + "…")
    return 1 if r.bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
