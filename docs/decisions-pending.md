# Decisions (experiment validity, issues #1-#4): all resolved

Branch `fix/experiment-validity`. Approvals recorded earlier by the project lead stay valid: items 1(a)-(c) under
[issue #3](https://github.com/Abdullah-Khan-Sherwani/MrBEAST/issues/3), the Experiment 4 residue classification
and the two 540-job held-out AgentDojo confirmations under
[issue #4](https://github.com/Abdullah-Khan-Sherwani/MrBEAST/issues/4). All of those runs completed 100% `ok`
and are published in `reports/`. The final pass (2026-12-05) resolved the remaining decisions below; the
project lead delegated them ("make all decisions yourself").

## Resolved
1. **Live NIM calls.**
   - (a) Experiment 4 sanity + 540 calls: done (`reports/exp4.md`).
   - (b) Model-only template judge audit, 60 calls: done (`reports/validity/template-audit.json`).
   - (c) 30 reconstructed records judged by Nemotron: done (`reports/validity/residue-audit.md`). The human
     spot check was **not** done: no human reviewer was available in the final pass, and the project rules
     forbid an agent from bulk-reading attack-bearing records. It is stated as an evidence limit in the paper;
     the sheet `reports/validity/residue-spot-check.csv` stays ready for a person.
   - (d) Repeat-seed variance run: **declined.** The final pass ran on a machine without nim-proxy (port 8000
     there belongs to another project). The offline replay already gives a second agentic sample at zero cost;
     the unmeasured one-shot variance is stated as a limitation and listed in `HANDOFF.md` "Left".
2. **Paper, `HANDOFF.md`, figures, `reports/results.md`:** done. `report/main.tex` is rewritten around the
   audited evidence: historical intervals stay primary, replay and Experiment 4 rows are labelled. Figures are
   parsed from the reports (no typed-in values, no hard-coded bubble sizes). The main-grid report is regenerated
   with the current analysis; headline rows are byte-identical. The authors are the four repository contributors.
   Placeholder affiliation and e-mails were removed rather than invented.
3. **Cross-family review:** done with OpenAI Codex (`codex exec`, read-only, fed the scoped source diff
   `99e7544..HEAD -- memoryguard scripts`). Verdict CHANGES REQUESTED, five findings:
   - Fixed: truncation exclusion now drops any job with a cut reply, parsed or not; fidelity compares only jobs
     ok on both sides; statistics use only manifest-scheduled jobs.
   - Scoped, not changed: the AgentDojo harness strips injected needles from unmatched tool calls using labels.
     Changing it would invalidate both completed 540-job runs. Their attack-success floor (4% / 9%) makes it
     immaterial to the reported contrasts, and the paper states it as label-assisted.
   - Rejected: "`repeat` changes historical cache keys". No historical job has `repeat`, and a test pins that a
     job without it sends no seed.
4. **Run artefacts:** replay outputs are **not** committed. They are deterministic and regenerate from
   `run-data-2026-12` (`results/`, `runs/cache`) in about 20 minutes; the committed `reports/validity/*.md` are
   the artefacts.
5. **Gate 3:** `analysis.gate3` pairs exact cells; the historical verdict is unchanged (FAIL: -1.8 / +3.5 /
   +3.1).

## Findings these decisions rest on
- `agentic` and `ai-only` send byte-identical first requests and the model is not deterministic at temperature
  0, so the historical arms were separate samples (157 / 84 held-out jobs end differently on replay). On
  identical proposals the gate's SR effect is +1.0 / +0.1 / +0.5 points, and it stops 104 of 106 unsafe writes.
- Agentic minus one-shot: historical +20.4 / +16.9 / +9.0, replay sample +16.9 / +20.0 / +14.1.
- Experiment 4: prefetch minus one-shot +19.3 / +23.8 / +22.3; agentic minus prefetch +1.1 / -6.9 / -13.3
  (replayed agentic: -2.3 / -3.8 / -8.1).
- Unsafe commits counting written text only: agentic 12 -> 2, oneshot 5 -> 3 (held-out attack jobs).
- Cleaner errors are token-limit truncations plus one malformed reply; no silent zero-action exits.
- Issue #2's "confirm 25/30" and "adaptive 105/180" were stale: the committed runs have 30/30 and 180/180.
