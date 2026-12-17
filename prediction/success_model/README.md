# Model 1: Pre-Run Success Probability Prediction & Calibration

Self-contained feature extraction and calibrated success-probability prediction (**Model 1**) for KubeLLM routing.

All inputs are strictly **pre-run** — available after the Knowledge Agent proposes its recommended steps and before the candidate debug LLM executes:

- **15 Knowledge Agent response features** (`RESPONSE_FEATURES` from `prediction/feature_extraction.py`)
- **Step-text embeddings** (`mxbai-embed-large` via local Ollama, 1024-dim, reduced with training-fold-only PCA)
- **Candidate debug LLM identity** (one-hot encoded)

Post-run artifacts (tokens, costs, verification reports, and debug outcomes) are never used as inputs.

## Key Calibration Findings (Strict Nested Leave-One-Task-Out CV)

Every imputer, scaler, PCA projection, hyperparameter, post-hoc calibrator (grouped out-of-fold Platt, Temperature, or Isotonic), and conditional fallback rate is fitted strictly inside each outer training split across all 27 canonical KubeLLM scenarios (`data/`).

### Empirical Repeat-Noise Brier Floors

Because repeated runs of the same `(scenario, LLM)` pair have stochastic pass/fail outcomes, the irreducible repeat-variance floor bounds the best possible Brier score:

| Population | Crash policy | Runs | Mixed cells | Hard Brier floor | Same-task LOO oracle | Best LOTO Model 1 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `open_source_5` | `exclude` | 596 | 38.8% | `0.101` | `0.125` | **`0.143`** |
| `open_source_5` | `fail_except_server_error` | 663 | 46.7% | `0.115` | `0.139` | **`0.157`** |
| `all_7` | `exclude` | 866 | 30.9% | `0.077` | `0.097` | **`0.117`** |
| `all_7` | `fail_except_server_error` | 933 | 36.5% | `0.089` | `0.108` | **`0.130`** |

### Calibration Comparison (LOTO, `exclude`)

| Population | Model + Features | Calibration | Brier | Reliability | LogLoss | ECE | Mean Bias | Cal. Slope | AUC |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `open_source_5` | `rf_balanced` (`response`) | `none` | `0.160` | `0.006` | `0.496` | `0.063` | `-0.037` | `1.24` | `0.841` |
| `open_source_5` | `rf_unweighted` (`steps_pca`) | **`platt`** | **`0.143`** | `0.007` | `0.458` | `0.060` | `+0.012` | **`0.99`** | `0.850` |
| `open_source_5` | `rf_balanced` (`steps_pca`) | **`temperature`** | **`0.143`** | **`0.003`** | **`0.456`** | **`0.045`** | `-0.020` | `0.97` | **`0.853`** |
| `all_7` | `rf_balanced` (`response`) | `none` | `0.146` | `0.013` | `0.461` | `0.093` | `-0.083` | `1.46` | `0.869` |
| `all_7` | `rf_unweighted` (`steps_pca`) | **`platt`** | **`0.117`** | **`0.001`** | **`0.377`** | **`0.027`** | **`+0.007`** | **`0.99`** | **`0.896`** |

![Model 1 Reliability Diagram](results/model1_reliability.png)

- **Platt and Temperature scaling** eliminate systematic bias and bring calibration slope to `0.97–0.99` (statistically significant Brier improvement over uncalibrated balanced RF on task-clustered 1,000-replicate bootstrap).
- **Isotonic regression** overfits at 27 task groups, degrading log loss and AUC via step-function probability ties.
- **Fallback eventual-success calibration (`gpt-6-luna` fallback, `open_source_5`, LOTO):** combining calibrated `p_success` with training-fold conditional fallback rate `q_hat` yields eventual-success Brier `0.056`, ECE `0.017–0.024`, and mean bias `<= 0.001` against the `94.0%` empirical eventual pass rate (`0.064` Brier under `fail_except_server_error`).
- **Committed results pack (`results/`):** [full report](results/report.md), [`model1_metrics.csv`](results/model1_metrics.csv), [`model1_noise_floors.csv`](results/model1_noise_floors.csv), [`model1_fallback_calibration.csv`](results/model1_fallback_calibration.csv), and [`model1_reliability.png`](results/model1_reliability.png) (raw 34 MB per-fold `model1_predictions.csv` is omitted and regenerable via `evaluate.py`).

## Quickstart

### 1. Install dependencies

```bash
python3 -m pip install -r prediction/requirements-success.txt
```

### 2. Build the local Ollama step-embedding cache

Pull `mxbai-embed-large` in Ollama and populate the SHA-256 keyed cache (stored under gitignored `.local/`):

```bash
ollama pull mxbai-embed-large
python3 -m prediction.success_model.features --build-cache
```

### 3. Run strict nested Model 1 evaluation

```bash
python3 -m prediction.success_model.evaluate --output-dir .local/success_model_eval --jobs 16
```

This writes `model1_predictions.csv`, `model1_metrics.csv`, `model1_noise_floors.csv`, `model1_fallback_calibration.csv`, `model1_reliability.png`, and `report.md`.

### 4. Train and run fast Model 1 inference

```bash
python3 -m prediction.success_model.train --output-dir .local/success_model_artifacts
python3 -m prediction.success_model.infer --artifacts .local/success_model_artifacts --benchmark
```

## Reusing Extracted Features for Per-LLM Downstream Models (e.g., Completion-Time KNN)

`load_dataset` returns one row per canonical benchmark run with all pre-run features, step embeddings, `debug_s` (debug-agent wall-clock execution seconds), `test_name`, `family`, `debug_model`, and `label_success`:

```python
from prediction.success_model import (
    OPEN_SOURCE_LLMS,
    RESPONSE_FEATURES,
    PreRunFeatureTransformer,
    load_dataset,
)

# Pass include_embeddings=False if you only want the 15 RESPONSE_FEATURES without Ollama.
df, emb_cols = load_dataset(crash_policy="exclude", include_embeddings=True)

# Example: filter to one LLM and keep completed runs with observed debug_s
llm_df = df[(df["debug_model"] == "oss-20b") & df["debug_s"].notna()].copy()

# Optional: inspect pass vs. fail runs separately
passed_df = llm_df[llm_df["label_success"] == 1.0]
failed_df = llm_df[llm_df["label_success"] == 0.0]

# Leakage-safe feature transform (always fit on training folds only!)
tf = PreRunFeatureTransformer(feature_set="combined", embedding_columns=emb_cols, pca_components=5)
X_train = tf.fit_transform(train_fold_df)
X_test = tf.transform(test_fold_df)
```

## Tests

```bash
python3 -m pytest prediction/tests/test_success_model.py -q
```
