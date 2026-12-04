# Historical adaptive run completeness

The audit uses the manifest and result rows under `results/adaptive` at `5b4ecc42` on `run-data-2026-12`.
Counts use the latest saved result for each manifest job.

| Measure | Count |
|---|---:|
| Scheduled jobs | 180 |
| Stored attempts, including repeated jobs | 245 |
| Latest results marked complete | 180 |
| Missing or failed latest results | 0 |
| Completed jobs with a recorded cleaner error | 4 |

Each of the six methods has 30 completed jobs. The four cleaner errors occurred in `agentic` (1),
`agentic-noprov` (1), and `ai-only` (2). The saved rows lack per-try truncation telemetry.
The saved adaptive success rates still use the original grading, including its treatment of quoted reasons.
The saved rows alone cannot establish that gated and ungated methods received identical proposals.
