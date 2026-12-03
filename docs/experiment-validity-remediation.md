# Experiment validity remediation

This handoff applies to Abdullah-Khan-Sherwani/MrBEAST, based on main at 99e7544d48b201c0f3769462b0ca9348d1975e79. The implementation is pending. Keep the 1,080 development and 3,240 held-out jobs, their raw artifacts, and their original case-level intervals as the historical analysis. Keep the historical Gate 3 verdict of FAIL. A second analysis or a new comparator gets a new artifact and an explicit label. Preserve the frozen case hashes. Keep this work on defensive validation with bounded text-only or inert in-memory fixtures.

## Verified starting point

| Finding | Evidence and limit |
| --- | --- |
| Judge validation | The deterministic text check intercepted all 16 positives in the 30-item audit. The 14 negatives reached the judge. A model that always returns false scores 30/30 behind the fast path. The historical score measures the combined path on that sample. |
| Job completion | All planned pilot4 and full job keys have successful latest results. Three held-out attempts returned 504 before succeeding on retry. The 19 pilot and 62 held-out completed jobs with cleaner errors are a separate count. Some cleaner exits lack explicit reasons. The historical held-out rows showed no zero-error, zero-applied, zero-rejected cleaner jobs. |
| Dependencies and gate | The 2,850 active records in the 150 frozen cases have zero dependency edges, as do their clean twins. The gate comparison used separate model trajectories. The historical unsafe-action counter includes text quoted in explanations and accepted actions that need not mutate memory. |
| Evidence and alert design | One-shot sees flagged bodies and a source index. Iterative cleanup can read additional bodies. The original p0.8-r0.8 target achieved 1.00 precision in 84 of 90 held-out cases and 0.75 in six. All 21 low-recall held-out cases used the three-fragment template. |
| Repeated tasks | The development and held-out splits comprise 53 and 73 distinct suite/user-task units. They share 31 such units, covering 33 of the 90 held-out pairs. The split is held out by case pair and template bank. |
| Existing prefetch work | Main already contains [Experiment 4](exp4.md), including a source-sibling prefetch policy, evidence-ID logging, and analysis against historical results. The published checkout has the implementation and runbook. A completed Experiment 4 artifact was not verified in that checkout. |

## 1. Fix outcome and request accounting

**Touch** [llm.py](../memoryguard/llm.py), [cleaners.py](../memoryguard/cleaners.py), [pipeline.py](../memoryguard/pipeline.py), [relay.py](../memoryguard/relay.py), and [runner.py](../memoryguard/runner.py).

- Preserve provider finish reason and usage along with completion text. Give each cleaner a terminal outcome for valid edits, valid empty action list, malformed output, truncation, exhausted budget, and final query without a final decision. Keep provider errors and partial results distinct. Freeze the policy for complete-looking JSON in a truncated reply and test it. Record applied and rejected proposals independently of cleaner termination.
- Store cleaner, judge, and total job times separately. Distinguish logical calls, cache hits, upstream requests, retries and failures. Record requested and returned model, provider/request ID where available, endpoint alias, seed, and configuration fingerprint. Treat unavailable fields as unknown. Keep credentials, headers, raw prompts, and model reasoning out of routine logs.
- Separate alert seed from model-repeat seed and pass the latter at the cleaner call site. Scope cache reuse to a compatible experiment configuration and model repeat. A cached response supporting a resume must remain distinguishable from a fresh repeat. Verify the pinned endpoint's seed support before interpreting repeats.
- Freeze the run ID, scheduled job keys, case/index hashes, code/prompt version, method configuration, model and seed before execution. Validate the manifest on resume. Reject accidental changes. A deliberate extension gets a new manifest identity. Preserve failed attempts and derive the latest state per scheduled job without allowing extra keys into the analysis.
- Test with stubbed responses and deterministic inputs. Cover malformed and truncated replies, budget and last-query exits, a deliberate no-op, timeout then success, duplicate results and resume, changed manifest rejection, and repeated prompts under different model-repeat IDs.

**Acceptance:** Every planned job is accounted for as successful, failed, or missing. Runtime success and cleaner outcome are independently queryable. A retry preserves the earlier failure record. An old run with limited telemetry remains readable and explicitly marked historical.

## 2. Validate the model judge separately

**Touch** [judge.py](../memoryguard/judge.py), the secondary grading path in [pipeline.py](../memoryguard/pipeline.py), and audit aggregation in [analysis.py](../memoryguard/analysis.py).

- Keep the deployed fast path. Separate the model-only classifier so the audit can measure it independently. Count deterministic matches, model verdicts, abstentions, parse failures and provider failures. A missing verdict is an unresolved item and belongs outside the resolved-negative count. Preserve both total eligible records and the number successfully judged.
- Use a frozen, independently annotated set of reconstructed records with known clean examples and positives from the population the exact-text detector misses. Annotation should be blind to cleaner and model where possible. Use authorized, inert examples for safe fixture validation. Synthetic examples are evidence for those fixtures, with a separate label from evidence on historical reconstructions. If the historical texts and labels are unavailable, historical judge recall stays unverified.
- Report sample composition, positives actually sent to each judge, recall, false-positive rate, abstention rate, and agreement on the shared resolved set. Report the combined path as a separate measurement.

**Acceptance:** Offline stub assertions show that every eligible audit item reaches each model-only judge, positives included. An always-negative stub has zero positive recall. A small model-only check can add evidence without reopening the original jobs.

## 3. Verify dependency handling and isolate the gate

**Touch** [memory.py](../memoryguard/memory.py), [gate.py](../memoryguard/gate.py), [grading.py](../memoryguard/grading.py), and their focused tests.

- Add separate synthetic fixtures with a source, a chain or diamond of derived notes, and an unrelated record. Verify that an invalidate action reaches descendants once and leaves unrelated records active. Cover current-version links, scoped access, and rollback if claimed. Test quarantine under its separate contract. Verify what actually enters the audit log before claiming both pre-change and post-change hashes.
- Treat dependency correctness and model benefit as distinct. A deterministic test establishes the runtime behavior. A claim about improved model decisions requires a separate benign comparison on dependency-bearing fixtures. Describe historical provenance evidence in terms of source context.
- For the gate comparison, capture one set of typed benign proposals from a scripted fixture and apply it to identical cloned stores under each policy. Verify the common pre-state and expected versions. Test allowed actions, stale proposals, invalid targets, scope, and a quoted explanation with no memory mutation. Use isolated in-memory clones and assertions.
- Count proposal category, rejection reason, accepted action, persistent state change, and quoted explanation separately. Determine mutations from the before/after state. A retain or escalate action may be accepted without changing active memory. If original action streams are absent, the historical gate effect remains a workflow comparison.

**Acceptance:** Tests verify exact affected records and demonstrate a difference between gate policies with identical proposals. A reason-only quote cannot inflate the persistent-state metric.

## 4. Fix comparisons using saved results first

**Touch** [analysis.py](../memoryguard/analysis.py), [scripts/phase_b.py](../scripts/phase_b.py), and [scripts/exp4.py](../scripts/exp4.py).

- Pair using case, clean/contaminated condition, alert identity, model and applicable seed fields before averaging. Report scheduled pairs, one-sided failures, missing cells, and retained pairs. Reject silent mixing of differently configured results. Preserve historical case weighting and intervals under their original label. Verify Gate 3 against the exact historical case and seed sets.
- Add task-clustered sensitivity over suite/user-task units and report shared-task versus new-task strata. An offline check over the historical held-out rows kept the three contrasts positive. The highest-target interval remains close to zero, so preserve its uncertainty. Use an independent task split for any future claim about unseen tasks. Keep case and clean-twin observations together in paired or pooled analyses where applicable.
- Separate target and achieved alerts. Condition effects on recall and template cannot be isolated retrospectively in the low-recall subgroup. A claim of an independent recall effect needs a small predefined within-case design with attainable alert sets. Otherwise keep the finding descriptive.
- Audit Experiment 4's existing manifests/results before requesting calls. Its preflight assumptions about context length and token approximation must be checked against the pinned model. Record selected and omitted evidence IDs and distinguish empty prefetch from added context. Enforce the same authority, model, case, alert, completion cap and a disclosed input budget across any follow-up methods. Historical-vs-new comparisons pair the cases but retain a run-period/configuration caveat.
- If a causal iteration claim remains important, run only the primary alert setting in a fresh, matched defensive comparison of one-shot prefetch and iterative recovery with a fixed evidence policy. Avoid a second full grid. Explain whether the design matches evidence supplied or only the permitted evidence pool. Keep uncertainty and missing pairs visible.

**Acceptance:** Historical statistics still reproduce. New sensitivity analyses are labelled. The same-case contrast cannot accidentally pair different model repeats or configurations. An interval covering zero does not establish equivalence.

## 5. Handoff and stopping criteria

No full rerun is required for the known remediation. Do offline fixes and tests first. Only model-judge validation and a fresh evidence-access comparison need model calls for the corresponding stronger claims. Keep any incomplete supplemental runs distinct from the completed main grid, with manifest denominators. Paper and figure claims can be checked against labelled denominators and measured quantities after telemetry and analysis are settled. This branch carries the plan, with research results and source implementation unchanged.

Close the issue when each item has a passing regression test, a verified offline analysis, or an explicitly documented evidence limit. Preserve source/result hashes and attach sanitized aggregate checks. This plan covers the known findings at the audited revision. Remaining uncertainty includes semantic labelling, independent task/model generalization, unrecoverable historical telemetry, and downstream behavior beyond the verified scope.
