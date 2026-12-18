# Exploratory run archive

This archive retains useful local evidence without changing the canonical
seven-export dataset. These records are not canonical benchmark comparisons:
they include dirty source trees, incomplete artifacts, small or uneven sample
sizes, and readiness failures. Do not combine their rates with the benchmark
catalog or use them to claim model superiority.

Every archived run config is named `run_config.archived.json`, not
`run_config.json`. The default `data_analysis/analyze.py --data data` discovery
therefore excludes this tree. If a focused analysis is needed, copy one
experiment and technique directory to a disposable location and restore the
run-config filename there; never rename the gate in this tracked archive.

The curation keeps sanitized case summaries and metrics, Ground Truth
check outcomes and timings, verifier verdict metadata, effective model IDs
and generation settings, aggregate counts, run-control completeness, and a
restricted provenance subset (`git_commit`, `git_dirty`, run ID). It omits
commands, expected/actual values, verifier prose, stdout/stderr, raw agent
transcripts, knowledge plans, prompts, endpoints, and private lane identifiers.
No raw tool transcript is included.

| Archive | Retained evidence | Limitation |
|---|---:|---|
| [`model-router-v0-2026-11-19/`](model-router-v0-2026-11-19/) | 405 paired exports and two router waves | Exploratory paired study; see archived report for validity and unknown outcomes. |
| [`gpt5nano-pilot-2026-03_04/`](gpt5nano-pilot-2026-03_04/) | 251 case summaries across 24 attempted runs | Historical, dirty source revisions; the original local analysis reported 82 integrity findings. |
| [`wrong-port-four-technique-poc-2026-09/`](wrong-port-four-technique-poc-2026-09/) | 10 `wrong_port` runs: 4 knowledge-agent-only, 2 all-steps, 2 step-by-step, 2 single-agent | One case, uneven repeats, dirty source; exploratory architecture evidence only. |
| [`glm-debug-smoke-pilot-2026-07/`](glm-debug-smoke-pilot-2026-07/) | 6 summaries across 3 cases and 2 attempts | First attempt had 3 errors without Ground Truth/verifier outcomes; second had 2 passes and 1 failure. |
| [`knowledge-agent-prototype-failures/`](knowledge-agent-prototype-failures/) | 2 early prototype summaries | Incomplete architecture-stage/error outcomes; not technique comparisons. |
| [`blocked-glm47-attempts-2026-07/`](blocked-glm47-attempts-2026-07/) | 2 archived run configs and provenance records | No case summaries were emitted; see the failure classification below. |
| [`parser-corrective-smokes-2026-09/`](parser-corrective-smokes-2026-09/) | 16 outcomes across 2 cases and 4 techniques | Eight dirty pre-fix runs and eight clean post-fix runs; outcome-only exports, not a comparative benchmark. |
| [`local-lab-consolidation-smoke-2026-09/`](local-lab-consolidation-smoke-2026-09/) | 4 `wrong_port` outcomes, one per technique | One smoke each; all Ground Truth passed, while single-agent Verification disagreed once. |
| [`knowledgeagentonly-vs-allsteps-interrupted-2026-09/`](knowledgeagentonly-vs-allsteps-interrupted-2026-09/) | 27 all-steps summaries and 26 Knowledge stage artifacts | First 270-attempt comparison stopped during Knowledge repetition 1; see the archive's integrity diagnosis. |
| [`knowledgeagentonly-vs-allsteps-integrity-stop-2026-09/`](knowledgeagentonly-vs-allsteps-integrity-stop-2026-09/) | 141 results: five complete suites and six cases from a partial suite | Stopped on a cleanup timeout; only repetitions 1–2 form complete pairs, so results are interim/exploratory. |
| [`knowledgeagentonly-vs-allsteps-cleanup-recovery-continuation-2026-09/`](knowledgeagentonly-vs-allsteps-cleanup-recovery-continuation-2026-09/) | 108 continuation outcomes plus derived analysis reconciling all 249 observations | Stopped during KAO repetition 5 after a cleanup postcondition found a configured image still present. Repetitions 1–4 provide 108 paired outcomes per technique; KAO rep 3 spans pre-patch and teardown-patch sources, and rep 5 is incomplete. See the [interim analysis](knowledgeagentonly-vs-allsteps-cleanup-recovery-continuation-2026-09/interim_analysis.md). |
| [`kao-singleagent-gpt5mini-2026-10/`](kao-singleagent-gpt5mini-2026-10/) | 270 outcomes and sanitized structured evidence across 11 source runs; 135 per technique | Same 27 cases and five planned repetitions; KAO iteration 5 was completed in a separate recovery queue. Dirty source provenance and different active stages; exploratory only. Includes the comparison and per-run Markdown reports. |
| [`prediction-pilot-2026-10/`](prediction-pilot-2026-10/) | 14 paired DebugAgent attempts across 3 cases and 3 candidates; 13 Ground-Truth scored | Planned 18 attempts; one runtime error left Ground Truth unknown and four unstarted. Harness evidence only, with incomplete candidate/task coverage; not a predictor or generalization result. |
| [`model-router-paired-v2-r1-2026-11-28/`](model-router-paired-v2-r1-2026-11-28/) | 405 frozen-plan DebugAgent attempts across 27 cases and 15 models; 131 final Ground Truth outcomes are unknown. | Exploratory single-wave evidence; see the pack report for outcome coverage. |
| [`model-calibration-2026-11-28/`](model-calibration-2026-11-28/) | 198 sandbox calibration attempts across 11 model tags; measures designed probes, not Kubernetes repair. | Exploratory single-wave evidence; see the pack report for outcome coverage. |
| [`operator-campaign-2026-12-05-a49cbebe/`](operator-campaign-2026-12-05-a49cbebe/) | 1 case outcome across 1 exported attempt | Operator campaign; 1 configured Ground Truth outcome(s) known; 0 attempt(s) lacked exportable structure and 0 planned attempt(s) were not started. |

The [model-router consumer v1 archive](model-router-consumer-v1-vulkan/) retains 540 case-plan-model pairings and its exploratory report. One Ground Truth outcome is unknown.

New sanitized packs use `scripts/archive_exploratory_run.py`, which reuses the
audit reader's allowlisted projections and requires explicitly reviewed model
IDs. It rejects linked inputs and existing destinations. Ground Truth check
names, statuses, and timings and verifier verdict metadata are retained;
commands, free-form results, and verifier prose are omitted. Missing or null
outcomes stay unknown. Run-control projections preserve queue completeness
and categorical stop reasons without exporting free-form cleanup diagnostics.
Raw evidence remains private under ignored `.local/`.

The two July GLM 4.7 attempts stopped before producing benchmark observations:
the earlier attempt was blocked by readiness/image-import failures (including a
RAG preparation error); the later attempt encountered Kubernetes API
authentication failures. Their raw multi-megabyte logs and stale PID markers
are intentionally not retained as benchmark data.
