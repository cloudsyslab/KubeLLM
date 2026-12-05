# DebugAgent model registry and calibration wave

## Research purpose

The registry separates four evidence types: public capability claims, the exact model artifact and quantization, observed runtime fit/compatibility, and KubeLLM Ground Truth outcomes. The purpose is to test whether any of those dimensions help explain which DebugAgent succeeds on which frozen incident-plan pair. A benchmark score or vendor tier is a prior to compare against measured repair outcomes; it is not a universal intelligence score.

The selected open-weight set spans 3B through 14B class models at Q4-family quantization, plus five hosted OpenAI references already probed or measured in this project. The optional Phi-4 14B tag remains in calibration and cannot enter the paired KubeLLM screen unless its exact tool-call and VRAM probes pass. Fit tiers of 8, 12, and 16 GiB are experimental resource budgets. They do not claim that each tier describes every consumer machine.

The tracked registry is [model_registry_consumer_calibration_v1.json](model_registry_consumer_calibration_v1.json). It records source links, artifact tags and digests, model-card benchmark claims with comparability caveats, historical screen outcomes, and pending probe fields. The 27-case historical results are single attempts per model-plan pair; timeout repairs, unknown outcomes, and incomplete costs remain distinct.

## Public benchmark priors

- [LiveCodeBench v6](https://github.com/LiveCodeBench/LiveCodeBench) provides a recent, contamination-aware coding reference. Its v6 release covers 1,055 tasks from May 2023 through April 2025. Scores copied from model cards remain vendor-reported until their exact evaluator and sampling settings are harmonized.
- [Berkeley Function-Calling Leaderboard v4](https://gorilla.cs.berkeley.edu/leaderboard.html) is a tool-call reference. Category, prompting mode, model revision, and harness are part of the result.
- [Terminal-Bench 2.0](https://arxiv.org/abs/2605.07161) probes terminal-agent work, but outcomes depend on the agent and environment.
- [SREGym](https://openreview.net/forum?id=a7Qa4CcHak) is closer to KubeLLM’s Kubernetes operations domain. Its results do not transfer automatically to our DebugAgent harness.

These benchmarks cover different abilities and should not be collapsed into a single rank. The microcalibration below is deliberately small and only measures specific behaviors that can be scored without a judge model.

## Calibration suite

[model_calibration_suite_v1.json](model_calibration_suite_v1.json) has six synthetic tasks in six categories:

1. Manifest edit with an exact JSON patch rubric.
2. Evidence-to-cause classification with a typed output rubric.
3. State-grounded, read-only tool call.
4. Multi-step inspect then patch sequence.
5. Recovery from a stale `resourceVersion`, requiring fresh-state inspection before retry.
6. Independent verification followed by a correct stop decision.

Tool calls are intercepted by a deterministic sandbox. No Kubernetes command or cluster mutation runs. Scoring checks exact function names/arguments, accepted safe tool paths, sandbox rejections, confirmed actions, and exact required final JSON fields; there is no LLM judge. For the recovery probe, eventual success after a rejected call is reported separately from an exact clean path. Each local model-task pair runs three times with distinct recorded seeds at 8,192 context tokens and a shared 2,048-token output ceiling. The generator temperature is left at the Ollama default to stay close to the current runner defaults. The result is a calibration signal, not a task-level KubeLLM success label and not evidence that a learned router will work.

Run on the lab’s private Ollama endpoint:

```bash
python3 data_analysis/run_model_calibration.py --dry-run
python3 data_analysis/run_model_calibration.py
```

The default schedule is 11 local models × 6 probes × 3 repeats = 198 slots. The exact tag digests and server version are checked before execution. Raw prompts, tool exchanges, and model responses stay in ignored `.local/model_calibration/`. `campaign.json` locks the suite/registry hashes and settings; `events.jsonl` is append-only; `attempts.csv`, `summary.json`, and `summary.md` are regenerated from that ledger. Resume an interrupted campaign only after reviewing the incomplete slot:

```bash
python3 data_analysis/run_model_calibration.py --resume --retry-interrupted
```

Request failures remain unknown. If a request failed transiently, retry only after fixing the cause and explicitly passing `--resume --retry-failed-requests`.

## Calibration wave results

The first full wave completed 198 scheduled attempts: 11 exact local tags × 6 synthetic probes × 3 repeats. It produced 188 model responses, including one response that exhausted the eight-turn tool limit, plus 10 tool-request errors. There were 73 strict task successes (38.8% of model responses; 36.9% of all scheduled slots). Nine tool requests were rejected because the Phi-4 14B tag does not support tools; one Qwen 3.5 9B request failed in Ollama's tool-call XML parser. No transport outages were observed.

Strict success requires the accepted tool path and exact, unfenced JSON fields. Across the 188 model responses, 132 had the expected semantic fields if a single Markdown code fence was stripped, while 75 matched those fields in strict unfenced JSON; 77 responses used a Markdown fence. This distinguishes answer content from typed-output compliance. It also means strict score is sensitive to formatting behavior.

Across the 99 tool-enabled slots, 89 requests produced model responses and 10 failed at the tool API/parser boundary. The model responses completed 71 accepted tool paths, of which 62 were exact; there were 40 unexpected calls, 55 sandbox error responses, and 9 successful recoveries after an error. These metrics distinguish model action quality from endpoint compatibility.

| Model tag | Strict successes / responses | Strict rate | Semantic final fields | Completed tool paths / tool responses | Tool request errors | Mean attempt seconds | Mean output tokens/s |
|---|---:|---:|---:|---:|---:|---:|---:|
| granite4.2:8b-q4_K_M | 16 / 18 | 89% | 16 | 7 / 9 | 0 | 14.3946 | 66.5797 |
| gemma4:e4b-it-q4_K_M | 13 / 18 | 72% | 13 | 9 / 9 | 0 | 7.2679 | 115.9543 |
| gemma4:e4b-it-qat | 12 / 18 | 67% | 12 | 8 / 9 | 0 | 11.226 | 74.8509 |
| qwen3.5:9b-q4_K_M | 9 / 17 | 53% | 10 | 8 / 8 | 1 | 11.663 | 61.9099 |
| ministral-3:14b-instruct-2512-q4_K_M | 8 / 18 | 44% | 14 | 9 / 9 | 0 | 3.5836 | 46.3826 |
| qwen3.5:4b-q4_K_M | 8 / 18 | 44% | 12 | 8 / 9 | 0 | 14.0186 | 94.9765 |
| gemma4:12b-it-qat | 4 / 18 | 22% | 18 | 9 / 9 | 0 | 10.3745 | 46.5232 |
| ministral-3:3b-instruct-2512-q4_K_M | 1 / 18 | 6% | 5 | 6 / 9 | 0 | 2.6775 | 106.1671 |
| ministral-3:8b-instruct-2512-q4_K_M | 1 / 18 | 6% | 16 | 7 / 9 | 0 | 3.2155 | 62.9189 |
| phi4-mini:3.8b-q4_K_M | 1 / 18 | 6% | 8 | 0 / 9 | 0 | 1.3669 | 94.9393 |
| phi4:14b-q4_K_M | 0 / 9 | 0% | 8 | 0 / 0 | 9 | 1.2467 | 46.5712 |

The strongest strict result in this six-probe set was Granite 4.2 8B Q4_K_M (16/18); Gemma 4 E4B Q4_K_M scored 13/18, and Gemma 4 E4B QAT scored 12/18. These are not general model rankings. Several models completed tool paths but lost strict credit for fenced or incorrect final JSON. For example, Gemma 4 12B QAT matched semantic final fields in all 18 responses but produced 14 fenced responses, leaving 4 strict task successes.

Capability-specific strict successes were: manifest edit 17/33; evidence classification 14/33; state grounding 16/29; multi-step tool execution 6/30; tool-failure recovery 9/30; verification and stopping 11/33. These are probes of six designed behaviors, not evidence that task difficulty has six stable clusters. The repeated variation supports expanding task dimensions before training or evaluating a router.

Compatibility findings: the exact Phi-4 14B Ollama tag is excluded from a tool-using paired wave because it rejected every tool-enabled request. Qwen 3.5 9B handled most tool requests but had one malformed tool-call XML parser error; preserve it as a compatibility anomaly. The other nine tags completed tool API requests, although their tool correctness varied. No tool command ran against Kubernetes.\n\nThe three new tool-capable local candidates also passed an 8,192-context memory-fit probe on the lab A40 using GPU memory scoped to the private Ollama process: Qwen 3.5 4B peaked at 3.78 GiB within its 8-GiB tier, Phi-4 Mini at 3.46 GiB within 8 GiB, and Granite 4.2 8B at 6.22 GiB within 12 GiB. Each was fully GPU-resident. The paired runner will remeasure per-attempt VRAM; the device itself was not capped at those tier sizes.

This run used the lab's dual NVIDIA A40 host and did not enforce per-model 8/12/16-GiB VRAM caps. The registry fit tiers remain hypotheses; the paired runner must still measure memory residency and resource fit. This microcalibration neither estimates model intelligence per parameter nor substitutes for the frozen-plan KubeLLM comparison.

## Paired KubeLLM wave

The paired outcome study reuses the same 27 selected cases and exact frozen KnowledgeAgent plans from `model-router-screen-v1b`. The plan artifacts stay immutable. The next wave should run three fresh attempts per exact plan/model pairing in three separate append-only campaign roots, with independent seeded candidate ordering. The 10 previously screened candidates remain in the comparisons; the newly registered candidates are added only after compatibility and resource-fit checks. Five OpenAI references provide measured hosted anchors, including low-cost and higher-capability tiers.

The canonical paired campaign runner records Ground Truth after DebugAgent, Verification agreement, post-verification integrity, timeouts and repairs after the DebugAgent deadline, errors/unknowns, tokens and provider cost, model digest, wall/debug time, Ollama warm-up, GPU residency and per-model VRAM. Task-family and plan-review annotations remain analysis fields only. They are never passed to a model or router. Calibration scores and external benchmark claims remain separate columns for later correlation.

The paired runner uses the same owner-scoped loopback Ollama endpoint as calibration (`127.0.0.1:11437`) for model digest checks, warm-up, inference, and GPU-residency telemetry. It rejects other hosts and ports instead of falling back to the default Ollama daemon.

Do not start the cluster campaign until the selected private-lane preflight passes and root free space meets both the runner’s 20 GB startup guard and the lane’s 20 GiB profile-start requirement. Keep teardown enabled and the storage guard intact. Unknown outcomes are not failures; a confirmed Ground Truth repair after the DebugAgent deadline is recorded separately from an in-budget pass.

## Interpretation limits

This work can identify repeated capability and difficulty patterns in this fixed suite and test whether public model dimensions align with its repair outcomes. It cannot establish population-wide model rankings, general intelligence per parameter, production routing gains, or an optimal resource objective. Any later router must be held out from the tasks used to define its calibration features.
