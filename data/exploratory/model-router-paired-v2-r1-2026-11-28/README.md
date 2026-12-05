# Paired model routing campaign

This frozen-plan campaign contains 405 attempts across 27 cases and 15 DebugAgent candidates, with one attempt per case and model pairing. The KnowledgeAgent response was replayed for each pairing.

Recorded runner status is 181 PASS, 93 FAIL, 90 TIMEOUT, and 41 ERROR. Final Ground Truth is 180 passed, 94 failed, and 131 unknown. Ground Truth after DebugAgent is 203 passed, 161 failed, and 41 unknown. These are separate checkpoints. All 405 attempts recorded passed teardown.

One Ground Truth integrity mismatch was recorded across the two checkpoints. Four external timeout recoveries lack the usual summary file and remain represented in the attempt ledger. The source history contains 42 recovery records. Their attempt outcomes remain represented in the data; recovery records remain with the source evidence on the lab.

The source report records a $8.7641 token-based cost estimate and explicitly marks four attempts incomplete. All 27 GPT-6.1 Terra attempts also lack a configured model price: their recorded debug cost is zero despite 866,469 debug tokens, and the source runner logged an unknown-price warning. At least 31 distinct attempts therefore have incomplete provider-cost coverage. The recorded estimate is partial; actual provider billing and Terra costs are unavailable. The original per-attempt values remain unchanged in the archive. Local GPU usage is measured separately and is not priced in this total.

| DebugAgent | Attempts | Final Ground Truth pass | Final Ground Truth fail | Final Ground Truth unknown |
| --- | ---: | ---: | ---: | ---: |
| gemma4:12b-it-qat | 27 | 0 | 0 | 27 |
| gemma4:e4b-it-q4_K_M | 27 | 0 | 4 | 23 |
| gemma4:e4b-it-qat | 27 | 1 | 6 | 20 |
| gpt-5-nano | 27 | 23 | 3 | 1 |
| gpt-6-luna | 27 | 26 | 1 | 0 |
| gpt-6.1-terra | 27 | 25 | 2 | 0 |
| gpt-6.2-astra | 27 | 26 | 1 | 0 |
| gpt-6.2-sol | 27 | 26 | 1 | 0 |
| granite4.2:8b-q4_K_M | 27 | 9 | 2 | 16 |
| ministral-3:14b-instruct-2512-q4_K_M | 27 | 0 | 10 | 17 |
| ministral-3:3b-instruct-2512-q4_K_M | 27 | 13 | 5 | 9 |
| ministral-3:8b-instruct-2512-q4_K_M | 27 | 2 | 7 | 18 |
| phi4-mini:3.8b-q4_K_M | 27 | 4 | 23 | 0 |
| qwen3.5:4b-q4_K_M | 27 | 11 | 16 | 0 |
| qwen3.5:9b-q4_K_M | 27 | 14 | 13 | 0 |

All 405 attempts recorded the same source Git commit, 5744009e0d3d6652e4dbf8a3c67c3d1121685bb5, with a dirty worktree. A single attempt per pair describes this run. It does not estimate reliable success probabilities or establish production routing value. The table uses final Ground Truth, and `attempts.json` retains both checkpoints, outcome availability, timeouts, verification metadata, modeled cost fields, and available resource measurements.

Structured records are allowlisted projections of the campaign report and ground-truth check artifacts. Prompts, plans, shell commands, raw outputs, private lane information, free-form errors, and host paths are omitted. Missing values remain unknown.
