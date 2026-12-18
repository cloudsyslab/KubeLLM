# Model 1: Pre-Run Success Probability Prediction & Calibration

Self-contained feature extraction and calibrated success-probability prediction (**Model 1**) for KubeLLM routing.

All inputs are strictly **pre-run** — available after the Knowledge Agent proposes its recommended steps and before the candidate debug LLM executes:

- **15 Knowledge Agent response features** (`RESPONSE_FEATURES` from `prediction/feature_extraction.py`)
- **Step-text embeddings** (`mxbai-embed-large` via local Ollama, 1024-dim, reduced with training-fold-only PCA)
- **Candidate debug LLM identity** (one-hot encoded)

Post-run artifacts (tokens, costs, verification reports, and debug outcomes) are never used as inputs.

## Evaluation limitations

This is an experimental baseline. The model configuration used by default was
selected after comparing results on the same outer cross-validation folds.
Those reported results do not independently validate that selection and may be
optimistic. Evaluate the selected configuration on an untouched held-out set or
nest the entire selection process before claiming generalization.

Only observed deterministic Ground Truth outcomes are used as success labels.
Missing outcomes remain unknown and are excluded from success model training
and evaluation. Previous results using `fail_except_server_error` inferred
failures for unknown outcomes and should not be used as Ground Truth results.

Within-scenario and model repeat variance is descriptive. It is not a proven
irreducible Brier score floor for models that use features that vary between
plans. Existing historical runs do not establish sequential fallback attempts,
so empirical fallback success and fallback predictions are unavailable.

The files in `results/` are historical outputs produced before these corrections.
They include inferred outcomes and unsupported fallback and floor claims. They
are retained for provenance and must not be used as validated results. Run the
corrected evaluation to produce new results.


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

### 3. Run grouped Model 1 evaluation

```bash
python3 -m prediction.success_model.evaluate --output-dir .local/success_model_eval --jobs 16
```

This writes `model1_predictions.csv`, `model1_metrics.csv`, `model1_within_cell_variance.csv`, `model1_fallback_calibration.csv`, `model1_reliability.png`, and `report.md`.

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
