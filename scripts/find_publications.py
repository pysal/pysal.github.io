#!/usr/bin/env python3
"""
find_publications.py — sort a batch of papers that may use PySAL.

Takes a list of papers found somewhere (Google Scholar alerts, a search) and
does for all of them what process_publication.py does for one suggestion. It
works in three steps, so that somebody can judge the results in between:

find    looks each paper up, drops those that are listed, were handled before
        or aren't published papers, reads the open text, and picks out the
        sentences that name PySAL. Writes results.json and report.md.
add     adds the papers marked "use": true in results.json to
        data/publications.yaml, and writes pr.md for the pull request.
record  remembers every paper in results.json, so that it isn't looked at
        again, and puts those that need a person on a checklist.

Input: a JSON list of {"title", "url", "by", "snippet"}; only "title" is
required. `by` is a line such as "A Author, B Author - Journal, 2026".

Verdicts in results.json:
    ready    the text has a sentence that says PySAL was used ("use": true)
    unclear  PySAL is named, but not clearly used, or only an excerpt says so
    check    the text couldn't be read, or the paper couldn't be identified
    skip     listed, handled before, not a published paper, or the text doesn't
             name PySAL

Stdlib only; reads PDFs if pdftotext is installed. Papers are read where they
are open to anyone. A site that refuses is left alone, and the paper goes on
the checklist.

Usage:
    python scripts/find_publications.py find papers.json --out DIR [--seen seen.json]
    python scripts/find_publications.py add DIR/results.json
    python scripts/find_publications.py record DIR/results.json --seen seen.json \\
        --checklist to-check.md
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import difflib
import hashlib
import html
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import process_publication as pp  # noqa: E402

WORKERS = 6
FULL_TEXT = 15_000  # characters; less than this is an abstract or a notice
GAPS = {  # seconds between requests to a service, as each asks
    "api.crossref.org": 1.05,
    "eutils.ncbi.nlm.nih.gov": 0.4,
    "www.ebi.ac.uk": 0.15,
}

HOSTS = {  # places that don't hold published papers
    "a preprint": r"arxiv\.org|biorxiv|medrxiv|researchsquare|preprints\.org|ssrn|osf\.io|techrxiv|chemrxiv",
    "a thesis": r"proquest|/etd|thes[ie]s|dissertation|diva-portal",
    "a book preview or a copy": r"books\.google|academia\.edu|researchgate\.net",
}

# Names that point to PySAL by themselves, and namesakes that need a closer look.
NAME = re.compile(
    r"py-?sal|python spatial analysis library|\b(?:libpysal|esda|mapclassify|momepy|spopt|pointpats|splot"
    r"|spglm|spint|spvcm|legendgram)\b|\b(?:spreg|giddy|mgwr)\b(?=.{0,80}(?:python|package|library|module))"
    r"|(?:python|package|library|module).{0,60}\b(?:spreg|giddy|mgwr|spaghetti|tobler|segregation|inequality)\b", re.I)
USED = re.compile(
    r"\b(us(?:ed|ing|es|e)|utili[sz]\w+|implement\w*|comput\w+|calculat\w+|perform\w*|conduct\w*|appl(?:y|ied|ying)"
    r"|estimat\w+|construct\w*|generat\w+|employ\w*|carried out|fitted|ran|run|via|rel(?:y|ied|ies) on|based on"
    r"|built (?:on|with|using)|deriv\w+|obtain\w+|measur\w+|assess\w*|identif\w+|creat\w+|adopt\w*|through"
    r"|processed|analy[sz]ed|executed|leverag\w+|with the|by the)\b", re.I)
HEDGE = re.compile(
    r"\b(such as|packages like|tools like|libraries like|libraries include|packages include|for example|e\.g\."
    r"|future (?:work|research|stud|version)|could (?:be|use)|can be (?:used|computed|implemented)|may (?:be|use)"
    r"|alternativ\w+|similar to|unlike|compared (?:to|with)|in contrast to|available in|also exist)\b", re.I)
VERSION = re.compile(  # "libpysal 4.14.1", "PySAL (v2.6)": a list of what the work ran on
    r"\b(?:py-?sal|libpysal|esda|mapclassify|momepy|spopt|pointpats|splot|spreg|giddy|mgwr)\b"
    r"[\s(,=]{1,3}(?:v|ver|version)?\.?\s?\d+\.\d", re.I)
# The title of a PySAL reference is never evidence. Other marks of a reference
# also turn up in good sentences, so with a sign of use those are kept, as unclear.
TITLE = re.compile(
    r"PySAL\s*:\s*A |PySAL ecosystem\s*:|Rey,? S\.? ?J?\.?.{0,30}Anselin,? L.{0,80}(?:19|20)\d\d", re.I)
REFERENCE = re.compile(
    r"doi\.org/|\bdoi:|\[(?:google scholar|crossref|pubmed)\]|In:? Handbook of|(?:Geogr|Rev|J)\. [A-Z][a-z]+\.", re.I)
ENDS = re.compile(r"\b(?:al|Fig|Figs|Eq|Eqs|Ref|Refs|Sect?|Tab|No|Dr|vs|cf|ca|approx|e\.g|i\.e|v|ver|St|[A-Z])\.$")


# --------------------------------------------------------------------------- http


class Slow:
    """Keeps requests to one service apart, however many threads ask."""

    def __init__(self):
        self.lock, self.next = threading.Lock(), {}

    def wait(self, host: str) -> None:
        gap = GAPS.get(host)
        if not gap:
            return
        with self.lock:
            at = max(time.monotonic(), self.next.get(host, 0))
            self.next[host] = at + gap
        time.sleep(max(0, at - time.monotonic()))


slow = Slow()
_fetch = pp.fetch


def fetch(url: str, accept: str = "application/json", token: str | None = None) -> bytes | None:
    """process_publication.fetch, slowed down, and kept on disk if CACHE is set."""
    path = CACHE and os.path.join(CACHE, hashlib.sha256(f"{accept} {url}".encode()).hexdigest())
    if path and not token and os.path.exists(path):
        with open(path, "rb") as fh:
            return fh.read() or None
    slow.wait(urllib.parse.urlsplit(url).netloc)
    data = _fetch(url, accept=accept, token=token)
    if path and not token:
        with open(path, "wb") as fh:
            fh.write(data or b"")
    return data


CACHE = ""
pp.fetch = fetch  # used by its Crossref, Europe PMC and PubMed Central calls


def public(url: str) -> bool:
    """Whether an address found in an alert is an ordinary public web page."""
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.port not in (None, 80, 443):
        return False
    try:
        return all(ipaddress.ip_address(a[4][0]).is_global for a in socket.getaddrinfo(u.hostname, None))
    except (OSError, ValueError):
        return False


class PublicOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not public(newurl):
            raise urllib.error.URLError("redirected to a private address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def page(url: str) -> tuple[str, str]:
    """The text of an open page or PDF, and the DOI it declares. Asks once, and takes no for an answer."""
    path = CACHE and os.path.join(CACHE, "page-" + hashlib.sha256(url.encode()).hexdigest())
    data = b""
    if path and os.path.exists(path):
        with open(path, "rb") as fh:
            data = fh.read()
    elif public(url):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": pp.UA, "Accept": "text/html,application/pdf"})
            with urllib.request.build_opener(PublicOnly).open(req, timeout=pp.TIMEOUT) as resp:
                data = resp.read(pp.MAX_BYTES)
        except (OSError, ValueError, urllib.error.URLError):
            data = b""
        if path:
            with open(path, "wb") as fh:
                fh.write(data)
    if data[:5] == b"%PDF-":
        if not shutil.which("pdftotext"):
            return "", ""
        try:
            out = subprocess.run(["pdftotext", "-q", "-", "-"], input=data, capture_output=True, timeout=60).stdout
        except subprocess.TimeoutExpired:
            return "", ""
        return re.sub(r"-\n(?=[a-z])", "", out.decode("utf-8", "replace")), ""
    h = data.decode("utf-8", "replace")
    m = re.search(r'<meta[^>]+name=["\'](?:citation_doi|dc\.identifier(?:\.doi)?)["\'][^>]+content=["\']'
                  r'(?:doi:|https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/[^"\']+)', h, re.I)
    h = re.sub(r"(?is)<(script|style|nav|header|footer)\b.*?</\1>", " ", h)
    h = re.sub(r"(?i)</(?:p|div|li|h\d|td|tr|section)>", "\n\n", h)
    return html.unescape(re.sub(r"<[^>]+>", "", h)), m.group(1).strip() if m else ""


# ---------------------------------------------------------------------- sentences


def body(text: str) -> str:
    """The text without its reference list."""
    heads = [m.start() for m in re.finditer(
        r"(?im)^\s*(?:\d+\.?\s*)?(?:references|bibliography|literature cited|works cited)\s*:?\s*$", text)]
    heads = [h for h in heads if h > len(text) * 0.4]
    return text[:heads[0]] if heads else text


def sentences(text: str) -> list[str]:
    out: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        part: list[str] = []
        for s in re.split(r"(?<=[.!?])\s+(?=[A-Z(“\"])", re.sub(r"\s+", " ", para).strip()):
            if part and ENDS.search(part[-1]):
                part[-1] += " " + s
            else:
                part.append(s)
        out += part
    return out


def mentions(text: str) -> tuple[list[str], list[str]]:
    """Sentences that say PySAL was used, best first, and others that name it."""
    used, named = [], []
    for s in dict.fromkeys(sentences(text)):
        m = NAME.search(s)
        if not m or len(s) < 20 or TITLE.search(s):
            continue
        use = (USED.search(s) or VERSION.search(s)) and not HEDGE.search(s)
        if REFERENCE.search(s):
            if use:
                named.append(s)
            continue
        if len(s) > 1200:  # a table or a page without punctuation
            s = s[max(0, m.start() - 300):m.end() + 300]
            named.append(s)
        elif use:
            used.append(s)
        else:
            named.append(s)
    used.sort(key=lambda s: ("pysal" not in s.lower(), abs(len(s) - 200)))
    return used, named


def packages(sents: list[str], known: list[str]) -> list[str]:
    text = " ".join(sents)
    out = []
    for k in known:
        if k not in pp.COMMON_WORDS:
            if pp.names(k, text):
                out.append(k)
        elif re.search(rf"(?i)(pysal[’'s]*[ ./:-]+{k}\b|\b{k}[’'”\"]? (?:package|library|module)"
                       rf"|(?:package|library|module) [“\"'‘]?{k}\b)", text):
            out.append(k)
    return out


# --------------------------------------------------------------------------- find


def key(title: str) -> str:
    """Titles in alerts may be cut short, so only their start is compared."""
    return pp.squash(title.rstrip(" ….").removesuffix("..."))[:60]


def same(a: str, b: str) -> bool:
    """Whether title a, as an alert gives it, is title b. Alerts cut long titles with an ellipsis."""
    cut = a.rstrip().endswith(("…", "..."))
    whole, main = pp.squash(b), pp.squash(b.split(":")[0])
    a = pp.squash(a.rstrip(" …."))
    if not a:
        return False
    if cut:
        whole = whole[:len(a)]
    return a == main or difflib.SequenceMatcher(None, a, whole).ratio() > 0.92


def identify(item: dict, declared: str = "") -> pp.Paper | None:
    """The paper, from a DOI in its address or on its page, or from its title."""
    title = item["title"]
    for link in filter(None, (declared, urllib.parse.unquote(item.get("url", "")))):
        if pp.find_dois(link) or re.search(r"PMC\d{4,}", link):
            paper, _ = pp.look_up(link)
            if paper and same(title, paper.title):
                return paper
    q = urllib.parse.urlencode({"rows": 5, "query.bibliographic": title.rstrip(" …")[:250]})
    items = (pp.fetch_json(f"https://api.crossref.org/works?{q}") or {}).get("message", {}).get("items", [])
    hits = [p for p in (pp.from_csl(i, "Crossref") for i in items) if same(title, p.title)]
    hits.sort(key=lambda p: p.kind not in pp.PUBLISHED)  # a published version before its preprint
    if hits:
        paper, _ = pp.look_up(hits[0].doi)
        return paper or hits[0]
    return None


def judge(item: dict, listed: list[dict], known: list[str], pulls: list[dict]) -> dict:
    r = {**item, "verdict": "check", "why": "", "use": False, "evidence": "", "packages": [], "others": [],
         "text": "", "paper": None, "notes": []}

    def done(verdict: str, why: str) -> dict:
        r.update(verdict=verdict, why=why)
        return r

    if any(same(item["title"], e["title"]) for e in listed):
        return done("skip", "already listed")
    url = item.get("url", "")
    host = next((what for what, pat in HOSTS.items() if re.search(pat, url, re.I)), "")
    if host in ("a preprint", "a thesis"):
        return done("skip", host)

    paper = identify(item)
    text, source = "", ""
    if paper and paper.pmcid:
        text, source = pp.full_text(paper.pmcid), "PubMed Central"
    if len(text) < FULL_TEXT and url and not host:
        web, declared = page(url)
        web = body(web)
        if len(web) > len(text):
            text, source = web, urllib.parse.urlsplit(url).netloc
        if not paper and declared:
            paper = identify(item, declared)
    if paper:
        r["paper"] = {k: getattr(paper, k) for k in
                      ("title", "authors", "journal", "date", "doi", "pmcid", "kind", "source", "guessed_day")}
        res = pp.Result(paper=paper)
        pp.check_duplicate(res, listed, pulls, None)
        if not res.bad:
            pp.check_published(res)
        if res.bad:
            return done("skip", res.bad[0])
        r["notes"] = res.look

    full = len(text) >= FULL_TEXT
    r["text"] = source if full else ""
    used, named = mentions(text) if full else ([], [])
    if used:
        r.update(evidence=used[0], others=(used[1:] + named)[:5], packages=packages(used + named, known))
        if not paper:
            return done("check", f"uses PySAL according to {source}, but no DOI was found")
        r["use"] = True
        return done("ready", f"read at {source}")
    if named:
        r.update(evidence=named[0], others=named[1:6], packages=packages(named, known))
        return done("unclear", f"PySAL is named, but not clearly used (read at {source})")
    if full:
        return done("skip", f"the text at {source} doesn't name PySAL outside its references")
    snippet = pp.clean(item.get("snippet", "").replace("*", "")).strip("… ")  # search terms are in bold
    used, named = mentions(snippet)
    if used or named:
        r.update(evidence=(used or named)[0], packages=packages(used + named, known))
        return done("unclear", "only the excerpt could be read")
    return done("check", "the text isn't open" if paper else "no DOI was found, and the text isn't open")


def load_seen(path: str | None) -> dict:
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return {"papers": {}}


def find(args) -> int:
    global CACHE
    os.makedirs(args.out, exist_ok=True)
    if args.cache:
        CACHE = args.cache
        os.makedirs(CACHE, exist_ok=True)
    with open(args.papers, encoding="utf-8") as fh:
        items = list({key(i["title"]): i for i in reversed(json.load(fh)) if key(i["title"])}.values())[::-1]
    seen = load_seen(args.seen)["papers"]
    new = [i for i in items if key(i["title"]) not in seen]
    known = pp.package_names(pp.PACKAGES)
    with open(pp.LIST, encoding="utf-8") as fh:
        listed = pp.listed(fh.read())
    token = os.environ.get("GH_TOKEN")
    pulls = (_open_pulls(token) if token else [])
    print(f"{len(items)} papers, {len(items) - len(new)} handled before, {len(new)} to look at", file=sys.stderr)

    def one(item):
        try:
            return judge(item, listed, known, pulls)
        except pp.ServiceError as e:
            return {**item, "verdict": "retry", "why": str(e), "use": False, "evidence": "", "packages": [],
                    "others": [], "text": "", "paper": None, "notes": []}

    results = []
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        for n, r in enumerate(pool.map(one, new), 1):
            results.append(r)
            if n % 20 == 0:
                print(f"  {n}/{len(new)}", file=sys.stderr)
    dois: dict[str, str] = {}  # two alerts may give one paper under two titles
    for r in results:
        doi = ((r["paper"] or {}).get("doi") or "").lower()
        if doi and dois.setdefault(doi, r["title"]) != r["title"]:
            r.update(verdict="skip", why="the same paper as another in this batch", use=False)
    with open(os.path.join(args.out, "results.json"), "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(args.out, "report.md"), "w", encoding="utf-8") as fh:
        fh.write(report(results))
    count = {v: sum(r["verdict"] == v for r in results) for v in ("ready", "unclear", "check", "skip", "retry")}
    print(", ".join(f"{n} {v}" for v, n in count.items() if n), file=sys.stderr)
    return 0


def _open_pulls(token: str) -> list[dict]:
    out, n = [], 1
    while batch := pp.fetch_json(f"https://api.github.com/repos/{pp.REPO}/pulls?state=open&per_page=100&page={n}",
                                 token=token):
        out += batch
        n += 1
    return out


def report(results: list[dict]) -> str:
    """What was found, for whoever judges it."""
    heads = {"ready": "Ready", "unclear": "Unclear", "check": "To check by hand",
             "retry": "A service failed; run find again", "skip": "Skipped"}
    out = []
    for v, head in heads.items():
        rs = [(i, r) for i, r in enumerate(results) if r["verdict"] == v]
        if not rs:
            continue
        out += [f"## {head} ({len(rs)})", ""]
        for i, r in rs:
            p = r["paper"] or {}
            out.append(f"- [{i}] {p.get('title') or r['title']} — {p.get('journal') or r.get('by', '')} "
                       f"{p.get('date', '')} {p.get('doi', '')}".rstrip() + f" — {r['why']}")
            if r["evidence"]:
                out.append(f"  - quote: {r['evidence']}")
                out += [f"  - also: {s[:400]}" for s in r["others"]]
                out.append(f"  - packages: {', '.join(r['packages']) or 'none named'}")
        out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------------------- add


def add(args) -> int:
    with open(args.results, encoding="utf-8") as fh:
        chosen = [r for r in json.load(fh) if r["use"]]
    with open(pp.LIST, encoding="utf-8") as fh:
        text = fh.read()
    known = pp.package_names(pp.PACKAGES)
    added, refused = [], []
    for r in chosen:
        fields = {k: v for k, v in (r["paper"] or {}).items() if k in pp.Paper.__dataclass_fields__}
        res = pp.Result(paper=pp.Paper(**fields))
        if not fields:
            res.bad.append("it has no DOI")
        else:
            pp.check_duplicate(res, pp.listed(text), [], None)
            if not res.bad:
                pp.check_published(res)
        if set(r["packages"]) - set(known):
            res.bad.append("it names packages that aren't PySAL's")
        if not r["evidence"] or not (NAME.search(r["evidence"]) or r.get("accepted")):
            res.bad.append("its quote doesn't name PySAL")
        if res.bad:
            refused.append((r, res.bad[0]))
            continue
        form = pp.Form(evidence=pp.clean_quote(r["evidence"]), packages=sorted(r["packages"]))
        text = pp.insert(text, pp.render(res.paper, form), res.paper.date)
        added.append((r, res))
    for r, why in refused:
        print(f"not added: {r['title']}: {why}", file=sys.stderr)
    if added:
        with open(pp.LIST, "w", encoding="utf-8") as fh:
            fh.write(text)
        with open(os.path.join(os.path.dirname(args.results) or ".", "pr.md"), "w", encoding="utf-8") as fh:
            fh.write(pr_body(added))
    print(f"added {len(added)}, refused {len(refused)}", file=sys.stderr)
    return 1 if refused else 0


def pr_body(added: list[tuple[dict, pp.Result]]) -> str:
    n = len(added)
    out = [f"Adds {n} paper{'s' * (n != 1)} to the publications list.", "", "**To review**", "",
           "Read each quote, and tick the paper if the quote shows that it *used* PySAL, and doesn't only cite or "
           "mention it. Open the paper where the quote wasn't found in the full text.", ""]
    for r, res in added:
        p = res.paper
        url = "https://doi.org/" + urllib.parse.quote(p.doi, safe="/") if p.doi else \
            f"https://pmc.ncbi.nlm.nih.gov/articles/{p.pmcid}/"
        seen = f"Found at {pp.md(r['text'])}." if r["text"] else "**Not confirmed in the paper: please open it.**"
        out += [f"- [ ] [{pp.md(p.title)}]({url}), *{pp.md(p.journal)}*, {p.date}",
                f"  - “{pp.md(pp.clean_quote(r['evidence']))}” {seen}",
                f"  - Packages: {', '.join(sorted(r['packages'])) or 'none named'}"]
        out += [f"  - {note}" for note in res.look]
    out += ["", "Then:", "", "- **All ticked?** Merge this pull request, which publishes the papers.",
            f"- **Something to correct, or a paper that doesn't belong?** Edit `{pp.LIST}` in this pull request, "
            "then merge.", ""]
    return "\n".join(out)


# ------------------------------------------------------------------------- record


def record(args) -> int:
    with open(args.results, encoding="utf-8") as fh:
        results = json.load(fh)
    seen = load_seen(args.seen)
    today = dt.date.today().isoformat()
    lines = []
    for r in results:
        if r["verdict"] == "retry":
            continue
        state = "added" if r["use"] else {"ready": "declined", "skip": "skipped"}.get(r["verdict"], "to check")
        if state == "to check" and r.get("declined"):
            state = "declined"
        new = key(r["title"]) not in seen["papers"]
        seen["papers"][key(r["title"])] = {
            "title": r["title"], "doi": (r["paper"] or {}).get("doi", ""), "state": state, "why": r["why"], "on": today}
        if state == "to check" and new:
            p = r["paper"] or {}
            link = "https://doi.org/" + p["doi"] if p.get("doi") else r.get("url", "")
            where = p.get("journal") or r.get("by", "").split(" - ")[-1]
            quote = f" — “{r['evidence'][:300]}”" if r["evidence"] else ""
            lines.append(f"- [ ] {p.get('title') or r['title']}. *{where}*. {link} — {r['why']}{quote}")
    os.makedirs(os.path.dirname(os.path.abspath(args.seen)), exist_ok=True)
    tmp = args.seen + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(seen, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, args.seen)
    if lines and args.checklist:
        with open(args.checklist, "a", encoding="utf-8") as fh:
            fh.write(f"\n## Added {today}\n\n" + "\n".join(lines) + "\n")
    print(f"{len(seen['papers'])} papers remembered, {len(lines)} put on the checklist", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="step", required=True)
    p = sub.add_parser("find", help="look the papers up and sort them")
    p.add_argument("papers")
    p.add_argument("--out", required=True, help="folder for results.json and report.md")
    p.add_argument("--seen", help="papers handled before, as written by record")
    p.add_argument("--cache", help="keep what is fetched here, so that a second run is quick")
    p.set_defaults(run=find)
    p = sub.add_parser("add", help=f'add the papers marked "use" to {pp.LIST}')
    p.add_argument("results")
    p.set_defaults(run=add)
    p = sub.add_parser("record", help="remember the papers, and list those that need a person")
    p.add_argument("results")
    p.add_argument("--seen", required=True)
    p.add_argument("--checklist")
    p.set_defaults(run=record)
    args = ap.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
