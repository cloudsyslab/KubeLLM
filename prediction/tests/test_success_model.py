"""Unit tests for prediction/success_model (feature extraction, calibration, fallback, train & infer)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from prediction.success_model.calibration import (  # noqa: E402
    CalibratedSuccessModel,
    brier_decomposition,
    make_calibrator,
    success_metrics,
)
from prediction.success_model.features import (  # noqa: E402
    RESPONSE_FEATURES,
    PreRunFeatureTransformer,
    apply_crash_policy,
    extract_recommended_steps,
    scenario_family,
    text_key,
)
from prediction.success_model.infer import SuccessPredictor  # noqa: E402
from prediction.success_model.models import (  # noqa: E402
    FallbackRateEstimator,
    build_success_estimator,
)


def _synthetic_frame(n: int = 90, seed: int = 0) -> tuple[pd.DataFrame, list[str]]:
    rng = np.random.default_rng(seed)
    llms = np.array(["glm-4.7-flash:latest", "oss-20b", "gpt-6-luna"])
    data: dict[str, object] = {
        "debug_model": llms[np.arange(n) % len(llms)],
        "test_name": [f"task_{i // 9}" for i in range(n)],
        "family": [f"fam_{i // 18}" for i in range(n)],
        "iteration_index": (np.arange(n) % 3) + 1,
        "error_message": [""] * n,
    }
    for col in RESPONSE_FEATURES:
        data[col] = rng.uniform(0.0, 10.0, size=n)
    emb_cols = [f"step_emb_{i}" for i in range(8)]
    for col in emb_cols:
        data[col] = rng.normal(size=n)

    frame = pd.DataFrame(data)
    score = 0.7 * frame["step_emb_0"] + np.where(frame["debug_model"] == "gpt-6-luna", 1.2, -0.2)
    probs = 1.0 / (1.0 + np.exp(-score))
    frame["ground_truth_passed"] = rng.uniform(size=n) < probs
    frame["debug_s"] = rng.uniform(20.0, 200.0, size=n)
    frame = apply_crash_policy(frame, "exclude")
    return frame, emb_cols


def test_missing_ground_truth_stays_unknown_for_all_error_types():
    df = pd.DataFrame({
        "ground_truth_passed": [True, False, None, None, None, None, None],
        "error_message": ["", "", "Timed Out", "error parsing tool call (status code: 500)",
                          "server error (status code: 500)", "connection refused", ""],
    })
    result = apply_crash_policy(df, "exclude")
    assert result["label_success"].iloc[:2].tolist() == [1.0, 0.0]
    assert result["label_success"].iloc[2:].isna().all()
    with pytest.raises(ValueError):
        apply_crash_policy(df, "fail_except_server_error")


def test_extract_recommended_steps_and_scenario_family(tmp_path: Path):
    log = tmp_path / "stdout.log"
    log.write_text(
        "INFO starting run\n"
        "INFO Perform the actions suggested here: 1. Edit deployment.yaml\n"
        "         2. Run kubectl apply -f deployment.yaml\n"
        "         The relevant configuration file is located in this path: /tmp/deployment.yaml\n"
        "INFO done\n",
        encoding="utf-8",
    )
    steps = extract_recommended_steps(log)
    assert steps == "1. Edit deployment.yaml\n2. Run kubectl apply -f deployment.yaml"
    assert len(text_key(steps)) == 64
    assert scenario_family("readiness_missing_dependency") == "readiness"
    assert scenario_family("selector_env_variable_2") == "selector_env_variable"


def test_prerun_feature_transformer_shapes_across_feature_sets():
    frame, emb_cols = _synthetic_frame(90, seed=5)
    train, test = frame.iloc[:60], frame.iloc[60:]
    n_llms = train["debug_model"].nunique()

    expected_dims = {
        "llm_only": n_llms,
        "response": len(RESPONSE_FEATURES) + n_llms,
        "steps_pca": 4 + n_llms,
        "combined": len(RESPONSE_FEATURES) + 4 + n_llms,
    }
    for fs, dim in expected_dims.items():
        tf = PreRunFeatureTransformer(fs, embedding_columns=emb_cols, pca_components=4)
        x_tr = tf.fit_transform(train)
        x_te = tf.transform(test)
        assert x_tr.shape == (60, dim)
        assert x_te.shape == (30, dim)
        assert np.all(np.isfinite(x_tr))
        assert np.all(np.isfinite(x_te))


def test_calibrators_preserve_valid_probability_range():
    rng = np.random.default_rng(7)
    p = rng.uniform(0.05, 0.95, size=200)
    y = (rng.uniform(size=200) < p).astype(int)
    for method in ("none", "platt", "temperature", "isotonic"):
        cal = make_calibrator(method).fit(p, y)
        out = cal.transform(p)
        assert out.shape == p.shape
        assert np.all((out > 0.0) & (out < 1.0))


def test_brier_decomposition_identity_on_binned_probabilities():
    y = np.array([0, 0, 0, 1, 0, 1, 1, 1], dtype=float)
    p = np.array([0.15, 0.15, 0.15, 0.15, 0.85, 0.85, 0.85, 0.85], dtype=float)
    d = brier_decomposition(y, p, n_bins=10)
    exact_brier = float(np.mean((y - p) ** 2))
    assert np.isclose(d["reliability"] - d["resolution"] + d["uncertainty"], exact_brier)
    m = success_metrics(y, p)
    assert np.isclose(m["brier"], exact_brier)


def test_fallback_unavailable_and_end_to_end_predictor(tmp_path: Path):
    frame, emb_cols = _synthetic_frame(90, seed=3)
    m1 = CalibratedSuccessModel(
        PreRunFeatureTransformer("steps_pca", emb_cols, pca_components=4),
        build_success_estimator("rf_unweighted", seed=3),
        calibration="platt",
    ).fit(frame, group_col="test_name")
    with pytest.raises(ValueError, match="Sequential fallback"):
        FallbackRateEstimator().fit(frame)

    joblib.dump({"model": m1, "embedding_columns": emb_cols}, tmp_path / "model1_success.joblib")
    (tmp_path / "metadata.json").write_text(json.dumps({"crash_policy": "exclude"}), encoding="utf-8")

    predictor = SuccessPredictor.load(tmp_path)
    out = predictor.predict(frame.head(6))
    assert np.all((out["p_success"] > 0.0) & (out["p_success"] < 1.0))

    one = predictor.predict_one(frame.iloc[0].to_dict())
    assert set(one) == {"debug_model", "p_success"}


def test_unverified_fallback_results_are_unavailable():
    from prediction.success_model.evaluate import evaluate_fallback_eventual_success

    result = evaluate_fallback_eventual_success(pd.DataFrame(), {})
    assert result.loc[0, "status"] == "unavailable"
    assert "observed_eventual_rate" not in result.columns


def test_legacy_inferred_ground_truth_artifact_is_rejected():
    with pytest.raises(ValueError, match="inferred Ground Truth"):
        SuccessPredictor({}, {"crash_policy": "fail_except_server_error"})


def test_training_row_keeps_ground_truth_and_verifier_separate():
    from prediction.feature_extraction import build_training_row

    unknown = build_training_row("Check the pod", verification_status=True)
    assert unknown["label_success"] == ""
    assert unknown["verification_status"] == 1.0
    disagreement = build_training_row("Check the pod", verification_status=True, ground_truth_passed=False)
    assert disagreement["label_success"] == 0.0
    assert disagreement["verification_status"] == 1.0
    assert build_training_row("Check the pod", ground_truth_passed=True)["label_success"] == 1.0


def test_write_report_creates_markdown_in_output_dir(tmp_path: Path):
    from prediction.success_model.evaluate import write_report

    m1_metrics = pd.DataFrame(
        [
            {
                "crash_policy": "exclude",
                "population": "open_source_5",
                "scheme": "leave_one_task_out",
                "model": "rf_unweighted_steps_pca",
                "calibration": "platt",
                "brier": 0.143,
                "brier_ci_low": 0.12,
                "brier_ci_high": 0.16,
                "reliability": 0.004,
                "resolution": 0.11,
                "log_loss": 0.458,
                "ece": 0.052,
                "calibration_in_the_large": -0.008,
                "calibration_slope": 0.99,
                "auc": 0.85,
                "delta_brier_vs_rf_bal": -0.017,
                "sig_vs_rf_bal": True,
            }
        ]
    )
    noise_floors = pd.DataFrame([{"crash_policy": "exclude", "population": "open_source_5", "within_cell_variance": 0.101}])
    fallback_df = pd.DataFrame(
        [{"crash_policy": "exclude", "model": "rf_unweighted_steps_pca", "calibration": "platt", "eventual_brier": 0.056}]
    )
    write_report(tmp_path, m1_metrics, noise_floors, fallback_df)
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "Model 1 (Success Probability & Calibration)" in report
    assert "model1_reliability.png" in report


def test_predictor_rejects_unseen_model_including_constant_artifact():
    frame, emb_cols = _synthetic_frame()
    transformer = PreRunFeatureTransformer(feature_set="response", embedding_columns=emb_cols)
    model = CalibratedSuccessModel(transformer, build_success_estimator("lr"), calibration="none")
    frame = frame.copy()
    frame["label_success"] = 1.0
    model.fit(frame)
    predictor = SuccessPredictor({"model": model, "embedding_columns": []}, {"crash_policy": "exclude"})
    unseen = frame.iloc[:1].copy()
    unseen["debug_model"] = "model-not-in-training"
    with pytest.raises(ValueError, match="absent from training"):
        predictor.predict(unseen)
    assert predictor.predict(frame.iloc[:1]).shape[0] == 1


def test_transformer_direct_use_rejects_unseen_model():
    frame, emb_cols = _synthetic_frame()
    transformer = PreRunFeatureTransformer(feature_set="response", embedding_columns=emb_cols)
    transformer.fit(frame)
    known = frame.iloc[:1].copy()
    assert transformer.transform(known).shape[0] == 1
    known["debug_model"] = "model-not-in-training"
    with pytest.raises(ValueError, match="absent from training"):
        transformer.transform(known)


def test_single_class_fold_rejects_unseen_model():
    from prediction.success_model.evaluate import _fit_predict_binary

    frame, emb_cols = _synthetic_frame()
    train = frame.iloc[:30].copy()
    train["label_success"] = 1.0
    test = frame.iloc[30:31].copy()
    test["debug_model"] = "model-not-in-training"
    with pytest.raises(ValueError, match="absent from training"):
        _fit_predict_binary("lr", "response", emb_cols, 5, 0.3, train, test, 1)


def test_fold_baseline_rejects_unseen_model():
    from prediction.success_model.evaluate import _run_model1_fold

    frame, emb_cols = _synthetic_frame()
    frame.loc[60, "debug_model"] = "model-not-in-training"
    task = {"train_idx": list(range(60)), "test_idx": [60],
            "group_column": "test_name", "meta": {}}
    with pytest.raises(ValueError, match="absent from training"):
        _run_model1_fold(task, frame, emb_cols, 1)


def test_calibration_constant_fold_checks_candidate_coverage():
    frame, emb_cols = _synthetic_frame()
    transformer = PreRunFeatureTransformer(feature_set="response", embedding_columns=emb_cols).fit(frame)
    unseen = frame.iloc[:1].copy()
    unseen["debug_model"] = "model-not-in-training"
    with pytest.raises(ValueError, match="absent from training"):
        CalibratedSuccessModel._predict_base(transformer, None, 1.0, unseen)
