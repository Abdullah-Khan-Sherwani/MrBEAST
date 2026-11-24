# Agentic MemoryGuard

Agentic investigation and recovery of poisoned LLM memory, evaluated on AgentDojo with open-weight models on NVIDIA NIM.

- **Start here: [HANDOFF.md](HANDOFF.md)**: status, quick start, what is done and what is left.
- Plan: [Agentic MemoryGuard Code and Evaluation Plan-2.md](<Agentic MemoryGuard Code and Evaluation Plan-2.md>) (binding) and [the one-page proposal](MemoryGuard_One_Page_Proposal_Revised.pdf).
- End-of-project NIM runbook: [docs/phase-b.md](docs/phase-b.md). Rules for coding agents: [AGENTS.md](AGENTS.md).

## Defensive recovery smoke

The smoke runner compares `none`, `delete`, `oneshot`, and `agentic` on fictional catalog records.
It runs 48 paired jobs with up to 60 logical model calls through loopback nim-proxy.
The JSONL records achieved alert precision and recall, retained facts, residual retired markers,
blocked proposals, parser errors, and model cost. These checks measure text recovery on the fixed
fixtures. The outputs do not determine the AgentDojo feasibility or pilot gates.

```powershell
.\.venv\Scripts\python.exe scripts\recovery_smoke.py --model nvidia/nemotron-3.5-lightning-30b-a3b --seed 42 --out runs\defensive-recovery-seed42.jsonl
```
