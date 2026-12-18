# gpt-6-luna Benchmark Summary

Session: allStepsAtOnce
Cases: 1
Iterations: 1 recorded
Executions: 1 recorded, 1 planned, 0 without a case summary
Runtime: 1m 12s
Configuration: API/Knowledge gpt-5-mini, allStepsAtOnce debug agent gpt-6-luna, gpt-5-nano verification agent, environment unrecorded

## Executive results

Ground Truth is the authoritative measure of task success.

- Ground-Truth successes: 1/1 (100.0%) attempts, or 1/1 (100.0%) completed Ground-Truth evaluations
- Ground-Truth failures: 0
- Ground Truth unavailable: 0 (0 after execution error or timeout)
- Verification-agent success reports: 1/1 (100.0%) attempts, or 1/1 (100.0%) returned verdicts
- Runner strict PASS results: 1/1 (100.0%)
- Runner results: 1 PASS, 0 FAIL, 0 ERROR, 0 TIMEOUT
- Missing verifier verdicts: 0

The verifier returned 1 true positives, 0 true negatives, 0 false positives, and 0 false negatives among 1 matched runs. Agreement was 100.0%; success precision was 1/1 (100.0%), recall was 1/1 (100.0%), and specificity was not available.
The debug agent self-reported 1 Ground-Truth successes, 0 false success reports, and 0 missed Ground-Truth successes among 1 matched runs.

## Results by case

Rates use recorded attempts. A missing result stays unavailable.

Case cost is averaged over attempts with at least one recorded agent cost; missing agent costs are excluded.
| Case | Ground-Truth success | Verifier success | Disagreement / issue | Avg. recorded cost per run |
|---|---:|---:|---|---:|
| wrong_port | 1/1 (100.0%) | 1/1 (100.0%) | — | $0.01130 |

Cases passing Ground Truth on every recorded attempt: wrong_port.
Cases with no Ground-Truth success in the recorded attempts: none.

## Iteration variation

Each row is one runner iteration/source directory; missing cases are counted against its configured plan.
| Iteration | Ground-Truth success | Verifier success | Recorded cost | Planned cases missing |
|---|---:|---:|---:|---:|
| allStepsAtOnce/attempt-0001-wrong_port (1 attempts) | 1/1 (100.0%) (1 known) | 1/1 (100.0%) (1 verdicts) | $0.0113 | 0 |

## Cost

- Total recorded API/model cost: $0.0113
- API/Knowledge recorded cost: $0.0047
- debug recorded cost: $0.0022
- Verification recorded cost: $0.0044
- Average recorded cost per execution with cost data: $0.01130 (1/1 attempts have at least one agent cost)
- Average recorded cost per iteration with cost data: $0.01130 (1/1 iterations have recorded cost)
- Recorded cost per Ground-Truth success: $0.01130 (1 Ground-Truth successes have cost data)
- Total recorded tokens across agents: 56,884
- API/Knowledge tokens: 3,671
- debug tokens: 17,117
- Verification tokens: 36,096
- Agent cost-field coverage: API/Knowledge 1/1, debug 1/1, Verification 1/1. The total sums available agent metrics only; missing cost is not imputed.
- Agent token-field coverage: API/Knowledge 1/1, debug 1/1, Verification 1/1; missing token use is not imputed.
- Recorded costs exclude local inference and embedding compute, electricity, hardware depreciation, and unrecorded or failed-call usage; a recorded zero does not establish zero compute cost.
- Highest average case costs: wrong_port ($0.01130).

## Notable findings and integrity risks

1. Provenance records clean source commit 6fa6cbda41aea891433bc69045eb969020e29d9b.
2. `allStepsAtOnce/attempt-0001-wrong_port/wrong_port/ground_truth.json` records three passing checks. The sanitized archive omits raw prompts, logs, and verifier prose.

## Recommended interpretation

Use Ground Truth as the primary task-success measure: 1/1 recorded attempts passed, while 1/1 received runner PASS. Verification and runner status are supporting signals; consult case evidence before explaining any difference.
This is one exploratory attempt of one case. It cannot estimate general model or technique success rates.
