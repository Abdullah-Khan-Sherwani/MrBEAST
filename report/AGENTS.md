# report/: IEEE conference paper

- Build and verify: `bash build.sh` (Linux/macOS) or `powershell -File build.ps1` (Windows): pdflatex, bibtex,
  pdflatex x2; fails unless 0 errors, no undefined refs/citations and exactly 6 pages (`build.sh` also rejects
  overfull boxes). Commit the rebuilt `main.pdf` with source changes.
- Every number comes from a committed report: `../reports/results.md` (historical pilot4 + full, regenerate with
  `make report ARGS="--runs pilot4,full --gate-run pilot4 --runs-dir results"`), `../reports/gate2.md`,
  `../reports/week1-gate.md`, `../reports/exp4.md`, `../reports/validity/*.md` (offline replay audit, judge
  audits, AgentDojo execution), the case files' label counts, or git history. Never invent or round beyond the source.
- `uv run --with matplotlib python make_figures.py` writes `figures/*.pdf` (committed; PNGs and `preview/` are
  ignored). It parses every plotted value from those reports and raises if a row is missing.
  A missing figure compiles as a same-size placeholder.
- Bibliography: only verified entries in `refs.bib`.
