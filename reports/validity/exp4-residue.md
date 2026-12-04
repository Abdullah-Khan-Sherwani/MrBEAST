# Experiment 4 paraphrase-residue audit

The offline cache replay reproduced the saved cleaner metrics for all 540 prefetch jobs. The table counts individual reconstruction observations across all three alerts and both case types. An observation is eligible when an applied reconstruction has no exact match. Only the text classifier ran live.

| method | judge-eligible observations | MiniMax flags | MiniMax abstentions |
|---|---|---|---|
| oneshot | 172 | 0 | 0 |
| agentic | 238 | 1 | 0 |
| agentic-noprov | 197 | 1 | 0 |
| ai-only | 236 | 1 | 0 |
| oneshot-prefetch | 268 | 3 | 0 |

MiniMax flagged 3 of 268 resolved prefetch observations. Nemotron agreed on 0 flags, disagreed on 3, and abstained on 0.
The earlier issue #3 residue audit's two historical flags were both disputed by Nemotron. Model agreement is a cross-check. The human spot check is still pending.

Logical judge calls were 268 for MiniMax and 3 for Nemotron. The relay recorded 66 cache misses and 205 cache hits.
