> **Historical output, superseded.** This report predates corrections for unknown Ground Truth, unverified fallback, repeat variance and model-selection bias. Its unsupported claims must not be treated as validated results. Regenerate the evaluation with the corrected code.

# KubeLLM Model 1 (Success Probability & Calibration) — Strict Nested Evaluation Report

Every imputer, scaler, PCA projection, hyperparameter (`C`, PCA dim), post-hoc calibrator (Platt, Temperature, Isotonic), and conditional fallback rate was fitted strictly inside each outer training split.

## 1. Empirical Brier Noise Floors (Irreducible Repeat-Run Ceiling)

| crash_policy             | population    |   runs |   cells |   mixed_cell_share |   hard_brier_floor |   same_task_loo_brier |
|:-------------------------|:--------------|-------:|--------:|-------------------:|-------------------:|----------------------:|
| exclude                  | open_source_5 |    596 |     134 |              0.388 |              0.101 |                 0.125 |
| exclude                  | all_7         |    866 |     188 |              0.309 |              0.077 |                 0.097 |
| fail_except_server_error | open_source_5 |    663 |     135 |              0.467 |              0.115 |                 0.139 |
| fail_except_server_error | all_7         |    933 |     189 |              0.365 |              0.089 |                 0.108 |

## 2. Calibration Study (Leave-One-Task-Out, `open_source_5`, `exclude`)

| model                   | calibration   |   brier |   reliability |   resolution |   log_loss |   ece |   calibration_in_the_large |   calibration_slope |   auc |   delta_brier_vs_rf_bal | sig_vs_rf_bal   |
|:------------------------|:--------------|--------:|--------------:|-------------:|-----------:|------:|---------------------------:|--------------------:|------:|------------------------:|:----------------|
| rf_balanced_steps_pca   | temperature   |   0.143 |         0.003 |        0.109 |      0.456 | 0.045 |                     -0.02  |               0.973 | 0.853 |                  -0.018 | True            |
| rf_balanced_steps_pca   | platt         |   0.143 |         0.007 |        0.111 |      0.455 | 0.059 |                      0.01  |               0.989 | 0.852 |                  -0.018 | True            |
| rf_balanced_steps_pca   | none          |   0.143 |         0.005 |        0.108 |      0.457 | 0.064 |                     -0.027 |               1.133 | 0.855 |                  -0.017 | True            |
| rf_balanced_steps_pca   | isotonic      |   0.143 |         0.007 |        0.111 |      0.464 | 0.069 |                      0.01  |               0.876 | 0.846 |                  -0.017 | True            |
| rf_unweighted_steps_pca | platt         |   0.143 |         0.007 |        0.111 |      0.458 | 0.06  |                      0.012 |               0.994 | 0.85  |                  -0.017 | True            |
| rf_unweighted_steps_pca | isotonic      |   0.144 |         0.007 |        0.11  |      0.455 | 0.065 |                      0.013 |               0.928 | 0.843 |                  -0.017 | True            |
| rf_unweighted_steps_pca | temperature   |   0.144 |         0.005 |        0.109 |      0.46  | 0.053 |                      0.003 |               0.988 | 0.849 |                  -0.017 | True            |
| rf_unweighted_steps_pca | none          |   0.144 |         0.005 |        0.11  |      0.458 | 0.064 |                     -0.006 |               1.129 | 0.852 |                  -0.016 | True            |
| ensemble_lr_rf          | platt         |   0.149 |         0.003 |        0.101 |      0.468 | 0.038 |                      0.004 |               1.129 | 0.85  |                  -0.011 | True            |
| ensemble_lr_rf          | temperature   |   0.15  |         0.003 |        0.101 |      0.468 | 0.041 |                     -0.008 |               1.125 | 0.85  |                  -0.011 | True            |
| ensemble_lr_rf          | isotonic      |   0.15  |         0.006 |        0.104 |      0.469 | 0.056 |                      0.002 |               1.023 | 0.843 |                  -0.011 | True            |
| lr_steps_pca            | isotonic      |   0.15  |         0.007 |        0.106 |      0.488 | 0.062 |                      0.001 |               0.818 | 0.833 |                  -0.01  | False           |
| ensemble_lr_rf          | none          |   0.15  |         0.005 |        0.103 |      0.47  | 0.053 |                     -0.009 |               1.191 | 0.85  |                  -0.01  | True            |
| lr_steps_pca            | platt         |   0.15  |         0.004 |        0.101 |      0.469 | 0.047 |                      0.002 |               1.002 | 0.85  |                  -0.01  | False           |
| lr_steps_pca            | temperature   |   0.151 |         0.006 |        0.103 |      0.471 | 0.058 |                     -0.012 |               0.99  | 0.849 |                  -0.009 | False           |
| rf_unweighted_combined  | platt         |   0.151 |         0.005 |        0.1   |      0.474 | 0.061 |                      0.012 |               0.957 | 0.845 |                  -0.009 | False           |
| rf_unweighted_combined  | temperature   |   0.151 |         0.003 |        0.099 |      0.474 | 0.049 |                      0.004 |               0.963 | 0.844 |                  -0.009 | False           |
| lr_steps_pca            | none          |   0.151 |         0.006 |        0.103 |      0.474 | 0.061 |                     -0.006 |               0.916 | 0.847 |                  -0.009 | False           |
| rf_unweighted_combined  | none          |   0.153 |         0.005 |        0.099 |      0.478 | 0.062 |                     -0.01  |               1.236 | 0.844 |                  -0.007 | False           |
| rf_unweighted_combined  | isotonic      |   0.154 |         0.005 |        0.099 |      0.493 | 0.043 |                      0.007 |               0.827 | 0.832 |                  -0.006 | False           |
| rf_balanced_response    | platt         |   0.159 |         0.002 |        0.089 |      0.492 | 0.037 |                      0.003 |               1.004 | 0.838 |                  -0.002 | False           |
| rf_balanced_response    | temperature   |   0.159 |         0.003 |        0.093 |      0.492 | 0.041 |                     -0.032 |               1.01  | 0.841 |                  -0.002 | False           |
| rf_unweighted_response  | temperature   |   0.159 |         0.003 |        0.09  |      0.493 | 0.035 |                     -0.004 |               1.022 | 0.837 |                  -0.002 | False           |
| rf_unweighted_response  | platt         |   0.159 |         0.002 |        0.09  |      0.493 | 0.031 |                      0.006 |               1.017 | 0.837 |                  -0.002 | False           |
| rf_unweighted_response  | none          |   0.16  |         0.005 |        0.093 |      0.496 | 0.062 |                     -0.011 |               1.231 | 0.838 |                  -0     | False           |
| rf_balanced_response    | none          |   0.16  |         0.006 |        0.093 |      0.496 | 0.063 |                     -0.037 |               1.236 | 0.841 |                   0     | False           |
| rf_unweighted_response  | isotonic      |   0.162 |         0.005 |        0.09  |      0.529 | 0.04  |                      0.002 |               0.795 | 0.825 |                   0.002 | False           |
| rf_balanced_response    | isotonic      |   0.164 |         0.006 |        0.089 |      0.524 | 0.042 |                     -0.001 |               0.8   | 0.824 |                   0.003 | False           |
| lr_combined             | none          |   0.171 |         0.007 |        0.084 |      0.526 | 0.068 |                     -0.021 |               0.783 | 0.815 |                   0.01  | False           |
| lr_combined             | temperature   |   0.172 |         0.008 |        0.083 |      0.529 | 0.072 |                     -0.025 |               0.922 | 0.811 |                   0.012 | False           |
| lr_combined             | isotonic      |   0.173 |         0.004 |        0.078 |      0.579 | 0.051 |                      0.005 |               0.627 | 0.797 |                   0.013 | False           |
| lr_combined             | platt         |   0.173 |         0.004 |        0.077 |      0.532 | 0.059 |                      0.008 |               0.918 | 0.807 |                   0.013 | False           |
| lr_response             | none          |   0.177 |         0.007 |        0.077 |      0.548 | 0.069 |                     -0.01  |               0.805 | 0.799 |                   0.017 | False           |
| lr_response             | isotonic      |   0.179 |         0.008 |        0.08  |      0.591 | 0.046 |                      0.008 |               0.733 | 0.777 |                   0.019 | True            |
| lr_response             | temperature   |   0.181 |         0.008 |        0.077 |      0.559 | 0.079 |                     -0.017 |               0.937 | 0.795 |                   0.02  | True            |
| lr_response             | platt         |   0.183 |         0.008 |        0.073 |      0.564 | 0.07  |                      0.009 |               0.925 | 0.791 |                   0.022 | True            |
| llm_success_rate        | none          |   0.202 |         0.003 |        0.057 |      0.593 | 0.011 |                     -0.001 |               0.877 | 0.662 |                   0.041 | True            |

## 3. Best Calibration per Model (All Populations & Crash Policies, LOTO)

| crash_policy             | population    | model                   | calibration   |   brier |   brier_ci_low |   brier_ci_high |   log_loss |   ece |   calibration_in_the_large |   auc |   delta_brier_vs_rf_bal | sig_vs_rf_bal   |
|:-------------------------|:--------------|:------------------------|:--------------|--------:|---------------:|----------------:|-----------:|------:|---------------------------:|------:|------------------------:|:----------------|
| exclude                  | all_7         | rf_unweighted_steps_pca | platt         |   0.117 |          0.102 |           0.132 |      0.377 | 0.027 |                      0.007 | 0.896 |                  -0.03  | True            |
| exclude                  | all_7         | rf_balanced_steps_pca   | platt         |   0.118 |          0.102 |           0.134 |      0.381 | 0.025 |                      0.004 | 0.894 |                  -0.029 | True            |
| exclude                  | all_7         | rf_unweighted_combined  | platt         |   0.128 |          0.111 |           0.147 |      0.408 | 0.032 |                      0.007 | 0.878 |                  -0.019 | True            |
| exclude                  | all_7         | ensemble_lr_rf          | platt         |   0.129 |          0.116 |           0.144 |      0.408 | 0.024 |                      0.001 | 0.879 |                  -0.017 | True            |
| exclude                  | all_7         | lr_steps_pca            | isotonic      |   0.134 |          0.12  |           0.151 |      0.426 | 0.052 |                      0     | 0.862 |                  -0.012 | False           |
| exclude                  | all_7         | rf_balanced_response    | platt         |   0.136 |          0.119 |           0.155 |      0.427 | 0.031 |                     -0.004 | 0.868 |                  -0.011 | True            |
| exclude                  | all_7         | rf_unweighted_response  | platt         |   0.136 |          0.12  |           0.155 |      0.429 | 0.027 |                     -0     | 0.865 |                  -0.01  | True            |
| exclude                  | all_7         | lr_combined             | temperature   |   0.145 |          0.129 |           0.168 |      0.454 | 0.041 |                     -0.006 | 0.854 |                  -0.001 | False           |
| exclude                  | all_7         | lr_response             | none          |   0.153 |          0.131 |           0.182 |      0.48  | 0.042 |                     -0.005 | 0.834 |                   0.007 | False           |
| exclude                  | all_7         | llm_success_rate        | none          |   0.181 |          0.15  |           0.218 |      0.546 | 0.062 |                     -0     | 0.72  |                   0.034 | True            |
| exclude                  | open_source_5 | rf_balanced_steps_pca   | temperature   |   0.143 |          0.124 |           0.161 |      0.456 | 0.045 |                     -0.02  | 0.853 |                  -0.018 | True            |
| exclude                  | open_source_5 | rf_unweighted_steps_pca | platt         |   0.143 |          0.125 |           0.16  |      0.458 | 0.06  |                      0.012 | 0.85  |                  -0.017 | True            |
| exclude                  | open_source_5 | ensemble_lr_rf          | platt         |   0.149 |          0.132 |           0.166 |      0.468 | 0.038 |                      0.004 | 0.85  |                  -0.011 | True            |
| exclude                  | open_source_5 | lr_steps_pca            | isotonic      |   0.15  |          0.131 |           0.168 |      0.488 | 0.062 |                      0.001 | 0.833 |                  -0.01  | False           |
| exclude                  | open_source_5 | rf_unweighted_combined  | platt         |   0.151 |          0.13  |           0.171 |      0.474 | 0.061 |                      0.012 | 0.845 |                  -0.009 | False           |
| exclude                  | open_source_5 | rf_balanced_response    | platt         |   0.159 |          0.139 |           0.178 |      0.492 | 0.037 |                      0.003 | 0.838 |                  -0.002 | False           |
| exclude                  | open_source_5 | rf_unweighted_response  | temperature   |   0.159 |          0.138 |           0.178 |      0.493 | 0.035 |                     -0.004 | 0.837 |                  -0.002 | False           |
| exclude                  | open_source_5 | lr_combined             | none          |   0.171 |          0.142 |           0.201 |      0.526 | 0.068 |                     -0.021 | 0.815 |                   0.01  | False           |
| exclude                  | open_source_5 | lr_response             | none          |   0.177 |          0.15  |           0.214 |      0.548 | 0.069 |                     -0.01  | 0.799 |                   0.017 | False           |
| exclude                  | open_source_5 | llm_success_rate        | none          |   0.202 |          0.18  |           0.224 |      0.593 | 0.011 |                     -0.001 | 0.662 |                   0.041 | True            |
| fail_except_server_error | all_7         | rf_unweighted_steps_pca | platt         |   0.13  |          0.114 |           0.147 |      0.409 | 0.029 |                      0     | 0.887 |                  -0.021 | True            |
| fail_except_server_error | all_7         | rf_balanced_steps_pca   | platt         |   0.131 |          0.114 |           0.147 |      0.411 | 0.042 |                     -0     | 0.887 |                  -0.02  | True            |
| fail_except_server_error | all_7         | ensemble_lr_rf          | platt         |   0.135 |          0.125 |           0.148 |      0.422 | 0.028 |                      0.003 | 0.882 |                  -0.016 | True            |
| fail_except_server_error | all_7         | rf_unweighted_combined  | platt         |   0.137 |          0.12  |           0.157 |      0.431 | 0.039 |                      0.002 | 0.877 |                  -0.014 | True            |
| fail_except_server_error | all_7         | lr_steps_pca            | platt         |   0.14  |          0.125 |           0.156 |      0.433 | 0.035 |                      0.003 | 0.873 |                  -0.011 | False           |
| fail_except_server_error | all_7         | rf_balanced_response    | platt         |   0.145 |          0.131 |           0.161 |      0.452 | 0.04  |                      0.001 | 0.86  |                  -0.006 | True            |
| fail_except_server_error | all_7         | rf_unweighted_response  | platt         |   0.145 |          0.132 |           0.161 |      0.452 | 0.04  |                      0.003 | 0.859 |                  -0.006 | True            |
| fail_except_server_error | all_7         | lr_combined             | none          |   0.148 |          0.132 |           0.162 |      0.452 | 0.027 |                     -0.01  | 0.86  |                  -0.003 | False           |
| fail_except_server_error | all_7         | lr_response             | none          |   0.162 |          0.141 |           0.188 |      0.501 | 0.047 |                     -0.004 | 0.831 |                   0.011 | False           |
| fail_except_server_error | all_7         | llm_success_rate        | none          |   0.195 |          0.165 |           0.225 |      0.575 | 0.104 |                     -0     | 0.705 |                   0.043 | True            |
| fail_except_server_error | open_source_5 | rf_balanced_steps_pca   | none          |   0.157 |          0.136 |           0.177 |      0.485 | 0.044 |                     -0.005 | 0.84  |                  -0.011 | False           |
| fail_except_server_error | open_source_5 | ensemble_lr_rf          | temperature   |   0.158 |          0.138 |           0.179 |      0.485 | 0.036 |                     -0.008 | 0.846 |                  -0.01  | True            |
| fail_except_server_error | open_source_5 | rf_unweighted_steps_pca | none          |   0.158 |          0.138 |           0.178 |      0.487 | 0.041 |                     -0.008 | 0.841 |                  -0.01  | False           |
| fail_except_server_error | open_source_5 | lr_steps_pca            | temperature   |   0.16  |          0.139 |           0.181 |      0.491 | 0.041 |                     -0.005 | 0.841 |                  -0.007 | False           |
| fail_except_server_error | open_source_5 | rf_unweighted_combined  | temperature   |   0.162 |          0.139 |           0.186 |      0.498 | 0.036 |                     -0.011 | 0.833 |                  -0.005 | False           |
| fail_except_server_error | open_source_5 | rf_balanced_response    | temperature   |   0.166 |          0.145 |           0.19  |      0.509 | 0.025 |                     -0.007 | 0.829 |                  -0.001 | False           |
| fail_except_server_error | open_source_5 | rf_unweighted_response  | temperature   |   0.168 |          0.146 |           0.193 |      0.513 | 0.025 |                     -0.011 | 0.826 |                   0     | False           |
| fail_except_server_error | open_source_5 | lr_combined             | isotonic      |   0.173 |          0.149 |           0.202 |      0.536 | 0.054 |                      0.012 | 0.806 |                   0.006 | False           |
| fail_except_server_error | open_source_5 | lr_response             | none          |   0.183 |          0.154 |           0.224 |      0.563 | 0.06  |                     -0.008 | 0.794 |                   0.016 | False           |
| fail_except_server_error | open_source_5 | llm_success_rate        | none          |   0.219 |          0.203 |           0.238 |      0.629 | 0.073 |                     -0     | 0.64  |                   0.052 | True            |

## 4. Eventual Success Calibration with `gpt-6-luna` Fallback (`open_source_5`, LOTO)

| crash_policy             | model                   | calibration   |   runs |   eventual_brier |   eventual_log_loss |   eventual_ece |   eventual_mean_bias |   observed_eventual_rate |
|:-------------------------|:------------------------|:--------------|-------:|-----------------:|--------------------:|---------------:|---------------------:|-------------------------:|
| exclude                  | rf_unweighted_combined  | platt         |    596 |            0.056 |               0.21  |          0.017 |                0     |                    0.94  |
| exclude                  | ensemble_lr_rf          | isotonic      |    596 |            0.056 |               0.212 |          0.026 |               -0.001 |                    0.94  |
| exclude                  | rf_balanced_steps_pca   | isotonic      |    596 |            0.056 |               0.21  |          0.033 |                0.001 |                    0.94  |
| exclude                  | rf_unweighted_steps_pca | isotonic      |    596 |            0.056 |               0.211 |          0.034 |                0.001 |                    0.94  |
| exclude                  | rf_unweighted_combined  | temperature   |    596 |            0.056 |               0.212 |          0.021 |               -0.001 |                    0.94  |
| exclude                  | rf_unweighted_response  | isotonic      |    596 |            0.056 |               0.213 |          0.029 |               -0.001 |                    0.94  |
| exclude                  | lr_combined             | none          |    596 |            0.056 |               0.214 |          0.021 |               -0.004 |                    0.94  |
| exclude                  | rf_balanced_steps_pca   | platt         |    596 |            0.056 |               0.212 |          0.024 |                0.001 |                    0.94  |
| fail_except_server_error | rf_balanced_steps_pca   | isotonic      |    663 |            0.064 |               0.235 |          0.009 |               -0.001 |                    0.929 |
| fail_except_server_error | rf_balanced_steps_pca   | platt         |    663 |            0.064 |               0.238 |          0.008 |               -0.001 |                    0.929 |
| fail_except_server_error | rf_balanced_steps_pca   | temperature   |    663 |            0.064 |               0.238 |          0.01  |               -0.002 |                    0.929 |
| fail_except_server_error | rf_unweighted_steps_pca | isotonic      |    663 |            0.065 |               0.238 |          0.013 |               -0.001 |                    0.929 |
| fail_except_server_error | rf_unweighted_combined  | isotonic      |    663 |            0.065 |               0.238 |          0.013 |               -0.003 |                    0.929 |
| fail_except_server_error | rf_unweighted_combined  | platt         |    663 |            0.065 |               0.24  |          0.004 |               -0.004 |                    0.929 |
| fail_except_server_error | rf_balanced_steps_pca   | none          |    663 |            0.065 |               0.241 |          0.005 |               -0.003 |                    0.929 |
| fail_except_server_error | rf_unweighted_steps_pca | platt         |    663 |            0.065 |               0.241 |          0.009 |               -0.001 |                    0.929 |

![Model 1 Reliability](model1_reliability.png)
