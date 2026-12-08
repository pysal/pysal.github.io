# pysal.org

Source for [pysal.org](https://pysal.org), built with [Hugo](https://gohugo.io/)
(0.172 or later; CI pins the version in `.github/workflows/gh-pages.yml`).
No theme: the site's own templates are in `layouts/`.

## Local preview

```
hugo server
```

then open http://localhost:1313/.

## Where things live

| To change | Edit |
|---|---|
| Packages (description, layer, search keywords, citation, archived) | `data/packages.yaml` |
| Team and alumni | `data/team.yaml` |
| Books, courses, workshops and talks | `data/learn.yaml` |
| About page history timeline | `data/history.yaml` |
| Grants and the funding & partners strip | `data/funding.yaml` |
| Home page task tiles | `data/home.yaml` |
| The PySAL citation and BibTeX | `data/cite.yaml` |
| News | `content/news/*.md` |
| Community, install, user and developer docs | `content/community/`, `content/docs/` |
| Look and feel | `static/css/site.css`, `layouts/` |
| Filters, tabs and copy buttons | `static/js/site.js` |

### News: releases and highlights

`scripts/generate_news.py` runs nightly and opens a PR with a
`content/news/<pkg>_<version>.md` entry for each new package release. Release
entries feed the Releases tab on /news/, "Recent releases" on the home page,
and the version and date on each card on /packages/.

Any other news (an award, paper, event, ...) is a highlight: give it a `kind`
in its front matter, a one-sentence `description`, and a `link`:

```yaml
---
title: "spopt in JOSS"
date: 2022-06-14
description: "A new Journal of Open Source Software paper describes spopt."
kind: Paper        # Award | Paper | Event | Milestone | Funding | Community
link: "https://joss.theoj.org/papers/10.21105/joss.03330"
type: news
---
```

The newest highlight is featured on /news/ and the three newest appear on the
home page.
