#!/bin/bash
# Build report/main.pdf (pdflatex + bibtex) and fail on errors, undefined refs, overfull boxes or a page
# count other than 6. POSIX twin of build.ps1; needs pdflatex and bibtex on PATH.
set -euo pipefail
cd "$(dirname "$0")"
for step in tex bib tex tex; do
  if [ "$step" = bib ]; then
    bibtex main >/dev/null
  else
    pdflatex -interaction=nonstopmode -halt-on-error main.tex >/dev/null || { grep -m5 -A3 '^!' main.log; exit 1; }
  fi
done
if grep -qE 'undefined (references|citations)|(Reference|Citation) .* undefined' main.log; then
  echo 'undefined reference or citation'; exit 1
fi
if grep -q 'Overfull' main.log; then grep -A1 'Overfull' main.log; echo 'overfull box'; exit 1; fi
pages=$(grep -oE 'Output written on main\.pdf \([0-9]+' main.log | grep -oE '[0-9]+$')
[ "$pages" = 6 ] || { echo "expected 6 pages, got $pages"; exit 1; }
echo 'OK: report/main.pdf, 6 pages'
