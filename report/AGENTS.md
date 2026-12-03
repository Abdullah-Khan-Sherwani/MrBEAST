# report/: IEEE conference paper

- Build and verify: `powershell -File build.ps1` (pdflatex, bibtex, pdflatex x2; fails unless 0 errors,
  no undefined refs/citations, exactly 6 pages). Commit the rebuilt `main.pdf` with source changes.
- Every number comes from `../reports/results.md`, `../reports/gate2.md`, `../reports/week1-gate.md`,
  the case files' label counts, or git history. Never invent or round beyond the source.
- `python make_figures.py` writes `figures/*.pdf` (committed; PNGs and `preview/` are ignored).
  A missing figure compiles as a same-size placeholder.
- Author names, affiliation and e-mails are marked `% EDIT` in `main.tex`.
- Bibliography: only verified entries in `refs.bib`.
