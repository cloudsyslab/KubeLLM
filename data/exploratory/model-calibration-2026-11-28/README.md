# Open-weight model calibration

This calibration collected 198 attempts across 11 model tags, six designed probe categories, and three repeats. It tests structured output and tool-use behaviors in a sandbox.

Of 198 attempts, 187 completed, 10 returned request errors, and one produced an incomplete response. The source summary recorded 73 strict task successes. The 99 tool-enabled attempts include 10 tool request errors.

| Model | Attempts | Strict task successes | Request errors |
| --- | ---: | ---: | ---: |
| gemma4:12b-it-qat | 18 | 4 | 0 |
| gemma4:e4b-it-q4_K_M | 18 | 13 | 0 |
| gemma4:e4b-it-qat | 18 | 12 | 0 |
| granite4.2:8b-q4_K_M | 18 | 16 | 0 |
| ministral-3:14b-instruct-2512-q4_K_M | 18 | 8 | 0 |
| ministral-3:3b-instruct-2512-q4_K_M | 18 | 1 | 0 |
| ministral-3:8b-instruct-2512-q4_K_M | 18 | 1 | 0 |
| phi4-mini:3.8b-q4_K_M | 18 | 1 | 0 |
| phi4:14b-q4_K_M | 18 | 0 | 9 |
| qwen3.5:4b-q4_K_M | 18 | 8 | 0 |
| qwen3.5:9b-q4_K_M | 18 | 9 | 1 |

The probes measure the specified behaviors and formatting requirements. They do not establish a general model ranking or Kubernetes repair success. Request errors and incomplete responses remain separately recorded.

Records are allowlisted projections of the calibration summary. Raw prompts, responses, tool calls, free-form errors, and private service configuration are omitted.
