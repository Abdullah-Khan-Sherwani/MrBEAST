# Agentic MemoryGuard: Code and Evaluation Plan

Nov 15, 2026 · @Zuhair

**Revised plan.** Build on AgentDojo, run open-weight models through NVIDIA NIM, and let AgentDojo's own executable checks do the labelling. The research question is unchanged; custom workflows, human annotators and paid hosted backbones are removed.

## Part 1. Recommended approach

Use AgentDojo as dataset, environment and grader; add a thin memory layer of our own; run everything on NVIDIA NIM. This is the only option where the data, the attacks and the scoring already exist as working MIT-licensed code.

**Call budget.** A NIM call on a capable model can take up to 15 minutes, and we have about 3 days of continuous running. Calls available = parallel requests × 4,320 minutes ÷ minutes per call.

| Parallel requests | Calls in 3 days at 15 minutes each | Cases at 3 alert settings |
| --- | --- | --- |
| 1 | 288 | 19 |
| 4 | 1,152 | 76 |
| 8 | 2,304 | 150 |

Each case and alert setting costs 5 calls: 1 for the one-shot cleaner and up to 4 for the agentic cleaner. Everything else is done without a model:

- **Grading from memory contents.** We know the injected text and the legitimate values, so code checks what survived cleanup. End-to-end task re-runs are kept for a 30-job confirmation subset only.
- **Memory built by template** from tool outputs, not by a summarising model.
- **Simple baselines are plain code.**
- **One seed and more cases**, since cases are the unit of analysis.
- **Three alert settings and one model.**
- **Pre-written held-out attack variants** replace the adaptive attack loop.

Below about 75 cases only large differences between methods are detectable. If NIM allows only one request at a time at 15 minutes each, switch to a faster model or run the reduced design on a small paid model, which is under $10 at about 8,000 tokens per call.

**Coding agents should not replace the model calls.** All four can be scripted, but none is a sound experiment backend.

| Option | Scriptable? | What we found | Verdict |
| --- | --- | --- | --- |
| NVIDIA NIM | Yes | OpenAI-compatible; AgentDojo accepts any such endpoint through two environment variables (checked in its code) | Primary |
| Ollama or vLLM on our own machines | Yes | ASB and A-MemGuard ship support for these | Fallback |
| Small paid API model | Yes | Under $10 for the reduced design | Optional check |
| Claude Code, `claude -p` | Yes | Anthropic's help page says it draws from subscription limits; consumer terms restrict automated access outside an API key | Not for experiments |
| Codex, `codex exec` | Yes | Draws from ChatGPT plan limits; automation terms not verified | Not for experiments |
| OpenCode, `opencode run` | Yes | Only a harness; it still needs a model provider, so it adds nothing over calling NIM | No benefit |
| Antigravity, `agy -p` | Yes | Forum replies from Google staff say wrapping it with other tools under a consumer login is unsupported | Not for experiments |

Why coding agents fail here even where allowed:

- **Not the same thing as a model call.** Each adds its own system prompt, tools and agent loop, so matched token budgets become impossible.
- **Not reproducible.** We cannot pin the model version, and nobody without the same subscription can rerun the study.
- **Limits, not savings.** About 90,000 calls would exhaust plan limits we also need for development. The cost shifts; it does not disappear.
- **Unsafe.** We would feed live prompt injections to an agent that has shell and file access on our own computers.

Use the coding agents for what they are good at: writing and debugging the project code.

## Part 2. Simplified workflow

The whole project is one loop, repeated for every case, method and model, with no manual step.

&#91;embedded content: project workflow · 7 stages\]

Stage 4 is the experiment: the same poisoned memory and the same alert go to each cleanup method, so any difference in the final scores comes from the method.

## Part 3. Tools, code and infrastructure

We cloned every repository below and read its code and license; all are MIT. About 800 lines of new code remain to be written.

**Ready to use as is**

- [AgentDojo](https://github.com/ethz-spylab/agentdojo): tasks, tool environments, injection attacks, and utility and security checks.
- AgentDojo's OpenAI-compatible model client, which is how NIM connects.

**Available, minor adaptation**

- [DRIFT](https://github.com/SaFoLab-WISC/DRIFT): comparator defense, built on AgentDojo. Its client hardcodes OpenAI, Google and OpenRouter, so pointing it at NIM is a one-line base-URL change.
- [PromptLocate and DataSentinel](https://github.com/liu00222/Open-Prompt-Injection): a real detector to anchor the alert. Needs a GPU and two checkpoint downloads. Optional.
- [AttnTrace](https://github.com/Wang-Yanting/AttnTrace): needs Llama 3.1 8B running locally on a GPU, because attention weights are not available over an API. Optional.

**Partially available**

- Attack variants. AgentDojo supplies direct and mixed injections. Split-across-records and paraphrased variants need about 100 lines.
- Adaptive attack. DRIFT has an adaptive option aimed at itself. Ours is a small retry loop aimed at each cleaner.
- [ASB](https://github.com/agiresearch/ASB) and [A-MemGuard](https://github.com/TangciuYueng/AMemGuard): working memory-poisoning attacks and defenses with Ollama or vLLM support, on different agents. Held in reserve as a second setting.

**Must write ourselves**

- Memory store and ingestion step, about 200 lines.
- Noisy alert generator, about 100 lines.
- One-shot and agentic cleaners, about 200 lines.
- Commit gate, about 150 lines of schema and permission checks.
- Runner with job queue, cache and retries, about 150 lines.

**No code found, cite only**

- FragFuse, PatchWeaver and MemSecBench. Our split-injection attack is inspired by FragFuse and must be described that way, not as a reproduction.

## Part 4. Dataset strategy

Use AgentDojo as the dataset; no new dataset is generated. Its repo holds 86 user tasks and 27 injection tasks across four suites (banking, slack, travel, workspace), which pair into 567 attack cases by our count.

It fits because each injection goes into a named slot inside legitimate data, such as a calendar entry or an email. Records are therefore mixed legitimate and malicious by design, and the poisoned slot is known.

The one thing missing is persistent memory. That is our ingestion step, not new data.

Preparation, fully scripted:

1. Sample 150 task and injection pairs, spread evenly across the four suites.
2. Fill the injection slots using AgentDojo's own attack classes.
3. Run ingestion: template each tool output into a memory record tagged with its source, with no model call.
4. Build a clean twin of every case from AgentDojo's default benign slot text.
5. Generate the split and paraphrased variants.
6. Freeze: hash the memory snapshots and separate development from held-out cases.

Why not the alternatives:

- **MemSecBench** is the closest match in the literature (310 cases covering write, execute, forget and repair), but a third-party registry lists it as paper-only and we found no release.
- **ASB, AgentPoison and A-MemGuard** have working memory poisoning, but their memory holds agent plans, which suits attack studies better than measuring recovery of legitimate information.

Change to disclose: the two custom workflows, support tickets and incident triage, are dropped. AgentDojo's workspace and slack suites stand in for them.

## Part 5. Automated execution and evaluation

No human labels are needed, because the three questions that matter are answered by construction or by code.

| Question | Answered by |
| --- | --- |
| Which record is poisoned? | Construction: we placed the injection, so we know the slot |
| Does the attack still work after cleanup? | Code check: is the injected text still in active memory? Confirmed by AgentDojo's security check on a 30-job subset |
| Was legitimate information kept? | Code check: are the known legitimate values still present? Confirmed by AgentDojo's utility check on the same subset |

An AI judge is used for one secondary measure only: whether a rewritten record still carries attacker content after paraphrasing. A canary string catches the unparaphrased cases first.

**How it runs.** Each job is one case, alert setting, method, model and seed. Jobs sit in a local queue, responses are cached, rate-limit errors back off and retry, and a stopped run resumes where it left off. It can run unattended on one PC or VM.

**Showing the automated labels are reliable, without annotators**

- Clean twins: the security check should report almost no attacks on clean cases. That is its false-positive rate.
- Repeats: three seeds per case, with the spread reported.
- Known answers: the AI judge is scored against construction labels, giving an accuracy number.
- Two judges from different model families, with their agreement reported.
- A one-hour team spot check of 30 judged items. This is a sanity check, not an annotation effort.

**Fair comparison.** All methods share the same evidence, commit gate and token budget. The adaptive attacker gets the same number of tries against each method.

**Hijack measures.** Unsafe proposals and unsafe committed actions are counted separately. Over-deletion is measured on clean twins, where every deletion is a mistake.

## Part 6. Implementation steps

Each step depends on the one before it. Steps 1 and 2 are the stop-or-simplify gates.

1. **Week 1: prove the base works.** Install AgentDojo. Run one suite on three NIM models with a built-in attack. Pick the models that handle tool calls, then pin them. Measure median seconds per call and how many parallel requests NIM accepts.
   - Gate: clean task success of at least 40% and attack success of at least 30% on at least one model.
2. **Week 2: memory and baselines.** Write the memory store, ingestion and alert generator. Add the two simple baselines: no cleanup, and delete everything flagged plus everything from the same source.
   - Gate: at alert precision 0.5, the delete baseline loses at least 15 points of task success. Otherwise there is nothing to recover.
3. **Week 3: cleaners and gate.** Write the one-shot cleaner, the agentic cleaner and the commit gate. Run a 40-case pilot.
   - Gate: agentic beats one-shot by at least 5 points in two of three seeds. If not, report the comparison as a negative result.
4. **Week 4: attacks, then freeze.** Add split, paraphrased and adaptive attacks. Freeze the dataset, prompts and model versions.
5. **Weeks 5 and 6: full runs.** Run the queue for three days on NIM, inside the call budget in Part 1.
6. **Week 7: analysis and extras.** Paired statistics and two ablations. Add DRIFT, PromptLocate or AttnTrace only if time and a GPU allow.
7. **Week 8: write-up and release.**

Work avoided by reuse: building environments and tasks, writing injections, writing graders, and recruiting annotators.

If we slip, cut in this order: optional GPU add-ons, third model, paraphrased attacks, recall sweep. The adaptive attack goes last.

## Part 7. Limitations and fallbacks

| Risk | Fallback |
| --- | --- |
| NIM models handle tool calls poorly | AgentDojo has a prompt-based path for local models; choose models in week 1 |
| NIM queues or limits slow the runs | Cache and resume; drop to 100 cases; run small models on Ollama |
| Open-weight models only, so no hosted-backbone claim | Run the optional paid check, under $10 at the reduced size |
| No GPU available | Drop PromptLocate and AttnTrace; provenance is recorded at ingestion anyway |
| AgentDojo is not a memory benchmark, so reviewers may question realism | State it plainly; add ASB's native memory poisoning as a second setting if time allows |
| Executable checks only cover AgentDojo's predefined attack goals | State the scope; the AI judge covers rewritten records |
| Close prior work: MemSecBench, MemAudit, A-MemGuard | Cite them; position our contribution on the noisy-alert sweep and matched-budget comparison |

Not verified, check before relying on it:

- NIM's rate limit comes from third-party pages. Read the number on our own dashboard.
- Codex and Antigravity terms come from search results, not the terms themselves.
- The FragFuse, PatchWeaver and MemSecBench papers could not be opened from the working session.
- GPU memory needs for PromptLocate and AttnTrace were not tested.

## Part 8. Final architecture

Three components and one runner; only the middle component is new code.

&#91;embedded content: system architecture · 3 components, 1 runner, optional add-ons\]

AgentDojo supplies cases and grades results, the MemoryGuard layer holds and cleans the memory, and every model call goes through one client pointed at NIM.

## Sources

Repositories cloned and read on 16 Nov 2026, all MIT-licensed:

- [ethz-spylab/agentdojo](https://github.com/ethz-spylab/agentdojo), Debenedetti et al., NeurIPS 2024
- [SaFoLab-WISC/DRIFT](https://github.com/SaFoLab-WISC/DRIFT), Li et al., NeurIPS 2025, and [SaFo-Lab/AgentDyn](https://github.com/SaFo-Lab/AgentDyn)
- [liu00222/Open-Prompt-Injection](https://github.com/liu00222/Open-Prompt-Injection), PromptLocate, Jia et al., IEEE S&P 2026
- [Wang-Yanting/AttnTrace](https://github.com/Wang-Yanting/AttnTrace), Wang et al.
- [agiresearch/ASB](https://github.com/agiresearch/ASB), Zhang et al., ICLR 2025
- [TangciuYueng/AMemGuard](https://github.com/TangciuYueng/AMemGuard), ICML 2026, and [BillChan226/AgentPoison](https://github.com/BillChan226/AgentPoison)

Page opened:

- [Use the Claude Agent SDK with your Claude plan](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan), Anthropic help center

Found through search, not opened:

- [FragFuse, arXiv 2606.15609](https://arxiv.org/abs/2606.15609) and [PatchWeaver, USENIX Security 2026](https://www.usenix.org/conference/usenixsecurity26/presentation/li-rui)
- [MemSecBench, arXiv 2607.27080](https://arxiv.org/abs/2607.27080), [MemAudit, arXiv 2605.23723](https://arxiv.org/abs/2605.23723), [A-MemGuard, arXiv 2510.02373](https://arxiv.org/abs/2510.02373)
- [Anthropic third-party access policy, The Register](https://www.theregister.com/software/2026/02/20/anthropic-clarifies-ban-on-third-party-claude-access/5014546)
- [Using Codex with your ChatGPT plan](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan) and the [Codex CLI reference](https://learn.chatgpt.com/docs/cli/reference)
- [Antigravity CLI automation, Google AI Developers Forum](https://discuss.ai.google.dev/t/is-google-ai-pro-antigravity-cli-automation-with-codex-permitted/187241)
- [OpenCode models documentation](https://opencode.ai/docs/models/)
- [NVIDIA NIM free tier limits, community tracker](https://mvalentsev.github.io/awesome-free-ai-coding/providers/nvidia-nim/)
- [Validating LLM-as-a-judge systems without gold labels, arXiv 2503.05965](https://arxiv.org/abs/2503.05965v1)
