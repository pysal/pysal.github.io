---
title: "Developers"
description: "How PySAL packages are developed, tested, documented and released, and what a package needs to join the federation."
type : "docs"
---

PySAL is a federation of independently released packages. Each package
lives in its own repository under the [pysal GitHub
organization](https://github.com/pysal), has its own maintainers and
release schedule, and is bundled into the `pysal` meta-package, which is
released twice a year.

New to contributing? Start with the [community guidelines](/community/),
say hello on [Discord](https://discord.gg/BxFTEPFFZn), and look for issues
labelled *good first issue* in the package you use. Day-to-day work
follows the [GitHub standard operating
procedures](https://github.com/pysal/pysal/wiki/GitHub-Standard-Operating-Procedures):
fork the repository, work on a branch, and open a pull request against the
default branch. Every change is reviewed by another maintainer before it
is merged.

[libpysal](https://github.com/pysal/libpysal) and
[esda](https://github.com/pysal/esda) are good reference implementations
of everything below: copy their configuration when setting up a package.

## Package contract

To be included in the PySAL federation and the meta-package, a package
must meet the requirements below.

### Python and dependency versions

- Follow [SPEC 0](https://scientific-python.org/specs/spec-0000/), the
  Scientific Python ecosystem's minimum supported dependencies policy. A
  Python release is supported for at least 3 years after its initial
  release, and support for it may be dropped after that. SPEC 0 also
  recommends supporting core dependencies such as NumPy and pandas for at
  least 2 years after their release.
- Declare the supported range with `requires-python` and minimum
  versions in `pyproject.toml`, and test against them (see
  [Testing](#testing)).

### Structure and packaging

- Build from a `pyproject.toml` that holds the package metadata, its
  dependencies and optional dependency groups (for example `tests` and
  `docs`), and the tool configuration (ruff, pytest, coverage).
- Use a build backend such as setuptools, and take the version from git
  tags with [setuptools_scm](https://setuptools-scm.readthedocs.io/)
  rather than hard-coding it.
- Keep tests inside the package (`PACKAGE_NAME/tests/`). Test data is only
  used by the tests.
- Keep notebooks and other documentation sources outside the package, in
  `docs/` (and `notebooks/` if you have them).
- License the package under the BSD 3-Clause license.

A typical layout:

    PACKAGE_NAME/
        LICENSE.txt
        README.md
        pyproject.toml
        .pre-commit-config.yaml
        codecov.yml
        environment.yml
        .github/workflows/
            testing.yml
            build_docs.yml
            release_and_publish.yml
        ci/
            312-oldest.yaml
            312-latest.yaml
            314-latest.yaml
            314-dev.yaml
        PACKAGE_NAME/
            __init__.py
            tests/
        docs/
            Makefile
            source/
                conf.py
                index.md
                installation.md
                api.rst
                references.md
                _static/references.bib

### Code standards

- Lint and format with [ruff](https://docs.astral.sh/ruff/), configured in
  `pyproject.toml`, and run it through [pre-commit](https://pre-commit.com/)
  so every pull request is checked
  ([pre-commit.ci](https://pre-commit.ci/) runs it on GitHub).
- Import only the dependencies the package declares at module level.
  Optional dependencies are imported inside the functions that need them,
  and raise an informative `ImportError` when they are missing.
- Work with the shared data structures: spatial weights and graphs from
  `libpysal` (prefer the newer `libpysal.graph.Graph` in new code),
  GeoPandas data frames, and NumPy arrays.
- Use the example data in `libpysal.examples` or
  [geodatasets](https://geodatasets.readthedocs.io/) in tests, docstrings
  and notebooks, rather than shipping large datasets.

### Testing

- Test the public API with [pytest](https://docs.pytest.org/), and
  report coverage to [Codecov](https://about.codecov.io/).
- Run the tests on GitHub Actions for every pull request and push to the
  default branch, and on a schedule so breakage from upstream releases
  shows up quickly.
- Test a matrix of environments, each defined by a conda environment file
  in `ci/`:
  - **oldest**: the oldest supported Python with the minimum supported
    dependency versions;
  - **latest**: current releases on each supported Python;
  - **dev**: development versions of key upstream packages (NumPy,
    pandas, GeoPandas, ...), as an early warning;
  - plus macOS and Windows runs on the latest environment.
- Examples in docstrings are optional, but if they are given they must
  run and pass as doctests.

### Documentation

- Write docstrings for every user-facing function and class, following
  the [NumPy docstring
  standard](https://numpydoc.readthedocs.io/en/latest/format.html).
- Build the documentation with [Sphinx](https://www.sphinx-doc.org/),
  using:
  - [sphinx-immaterial](https://jbms.github.io/sphinx-immaterial/), the
    theme shared by the PySAL package docs;
  - `sphinx.ext.autodoc`, `sphinx.ext.autosummary` and
    `sphinx.ext.napoleon` for the API reference, generated from
    docstrings and listed in `api.rst`;
  - [MyST-NB](https://myst-nb.readthedocs.io/) so pages can be written
    in Markdown and notebooks rendered as user guides;
  - [sphinxcontrib-bibtex](https://sphinxcontrib-bibtex.readthedocs.io/)
    for citations, with references in `docs/source/_static/references.bib`
    cited as `` :cite:`key` ``.
- Build and publish the docs with GitHub Actions to the repository's
  `gh-pages` branch, so they are served at `https://pysal.org/PACKAGE_NAME/`.
  Run `make html` in `docs/` to check a build locally.
- Provide at least an installation page, an API reference and user-guide
  notebooks that walk through the main functionality.

### Releases

- Release on [PyPI](https://pypi.org/), as a [GitHub
  release](https://docs.github.com/en/repositories/releasing-projects-on-github),
  and on [conda-forge](https://conda-forge.org/).
- Releasing starts with a version tag. Pushing a tag such as `v1.2.0` to
  the pysal repository (not a fork) runs the `release_and_publish`
  workflow, which:
  1. builds the sdist and wheel and checks them with `twine check`;
  2. creates the GitHub release with automatically generated release
     notes;
  3. publishes to PyPI using [trusted
     publishing](https://docs.pypi.org/trusted-publishers/), so no API
     token is stored in the repository.
- The conda-forge bot then opens a pull request on the package's
  feedstock (`github.com/conda-forge/PACKAGE_NAME-feedstock`). Review and
  merge it, updating the recipe if dependencies changed.
- A nightly job on this website records each new release on the [News
  page](/news/#releases).

## Joining the federation

To propose a new package, or to bring an existing one under the pysal
organization, open a discussion on
[GitHub](https://github.com/orgs/pysal/discussions) or raise it at a
[monthly developer
meeting](https://github.com/orgs/pysal/discussions/1278). Decisions
follow the project's [governance](https://github.com/pysal/governance).
