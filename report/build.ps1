# Build report/main.pdf (pdflatex + bibtex) and fail on errors, undefined refs or a page count other than 6.
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    foreach ($step in 'tex', 'bib', 'tex', 'tex') {
        if ($step -eq 'bib') { bibtex main | Out-Host }
        else { pdflatex -interaction=nonstopmode -halt-on-error main.tex | Out-Null }
        if ($LASTEXITCODE -ne 0) { throw "$step step failed, see report/main.log" }
    }
    $log = Get-Content main.log -Raw
    if ($log -match 'undefined (references|citations)|(Reference|Citation) [^\n]* undefined') { throw 'undefined reference or citation' }
    if ($log -notmatch 'Output written on main\.pdf \((\d+)\s+pages') { throw 'page count not found' }
    if ($Matches[1] -ne '6') { throw "expected 6 pages, got $($Matches[1])" }
    'OK: report/main.pdf, 6 pages'
} finally { Pop-Location }
