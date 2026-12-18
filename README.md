# pysal.org

Source for [pysal.org](https://pysal.org), built with [Hugo](https://gohugo.io/)
(0.172 or later; CI pins the version in `.github/workflows/gh-pages.yml`).
No theme: the site's own templates are in `layouts/`.

## Building and testing

### Install Hugo

The site uses no Sass, so the standard Hugo build works (extended is not
needed). Match the version CI pins in `.github/workflows/gh-pages.yml` so local
builds behave like production: download it from
<https://github.com/gohugoio/hugo/releases> or use your package manager.

### Local preview

```
hugo server
```

then open http://localhost:1313/. Pages rebuild as you edit. Build output goes
to `public/`, which is git-ignored: CI builds the site fresh on every deploy.

To check on a phone, serve on your network address instead:

```
hugo server --bind 0.0.0.0 --baseURL http://<your-ip>:1313
```

### Before opening a PR

- Run the build CI runs and check it prints no `WARN` or `ERROR` lines:

  ```
  hugo --minify
  ```

- Check links survive a site served from a subpath (a fork's GitHub Pages,
  for example). Build with a base URL that has a path, and look for links in
  `public/` that start with `/` but not `/sub/`:

  ```
  hugo --minify --baseURL https://example.org/sub/
  ```

  In templates, pass paths to `relURL` without a leading slash
  (`"packages/" | relURL`); a leading slash drops the base URL's path.
  Root-relative links in markdown (`[team](/team/)`) are handled by
  `layouts/_default/_markup/render-link.html`.

- If you changed `scripts/generate_news.py`, run it and see what it would add:

  ```
  GH_TOKEN=$(gh auth token) python scripts/generate_news.py
  git status content/news/
  ```

  The site reads package versions from release entries titled
  `<pkg> <version>`, so keep that title shape.

## Where things live

| To change | Edit |
|---|---|
| Packages (description, layer, search keywords, citation, archived) | `data/packages.yaml` |
| Gallery of published work (rules for adding entries are in the file) | `data/gallery.yaml`, figures in `static/images/gallery/` |
| Publications using PySAL (rules for adding entries are in the file) | `data/publications.yaml` |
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
