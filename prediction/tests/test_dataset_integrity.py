"""Ensure predictor datasets surface the benchmark parser's integrity findings."""

import json
from pathlib import Path

import pytest

from prediction.success_model.features import _parse_validated_runs


def _case(run: Path, name: str, summary_truth, gt_truth, log_truth=None) -> None:
    case = run / name
    case.mkdir()
    (case / "summary.json").write_text(json.dumps({
        "test_name": name, "status": "PASS", "verified": True,
        "ground_truth_passed": summary_truth, "duration_s": 1, "metrics": {},
    }))
    (case / "ground_truth.json").write_text(json.dumps({"test_name": name, "passed": gt_truth}))
    (case / "config_effective.json").write_text(json.dumps({"test-name": name}))
    (case / "verification_report.meta.json").write_text(json.dumps({"verification_status": True}))
    (case / "verification_report.txt").write_text("")
    if log_truth is not None:
        (case / "stdout.log").write_text(f"Result: {log_truth}\n")


def _run(tmp_path: Path) -> Path:
    run = tmp_path / "iter-001"
    run.mkdir()
    (run / "run_config.json").write_text(json.dumps({"test_names": ["case"]}))
    return run


@pytest.mark.parametrize("conflict", ["json", "log"])
def test_conflicting_outcomes_abort_without_exposing_private_paths(tmp_path, conflict):
    run = _run(tmp_path)
    _case(run, "case", True, False if conflict == "json" else True,
          "FAILED" if conflict == "log" else None)
    with pytest.raises(ValueError) as error:
        _parse_validated_runs(run)
    code = "ground_truth_outcome_mismatch" if conflict == "json" else "ground_truth_log_outcome_mismatch"
    assert code in str(error.value)
    assert str(tmp_path) not in str(error.value)


def test_unknown_ground_truth_and_unrelated_validation_findings_remain_visible(tmp_path):
    run = _run(tmp_path)
    _case(run, "case", None, None)
    # An absent aggregate and missing Ground Truth are findings, but the latter
    # remains unknown rather than being turned into a failed task.
    with pytest.warns(UserWarning, match="invalid_or_missing_boolean"):
        records = _parse_validated_runs(run)
    assert records.loc[0, "ground_truth_passed"] is None

@pytest.mark.parametrize("artifact,field", [
    ("summary.json", "test_name"),
    ("config_effective.json", "test-name"),
    ("ground_truth.json", "test_name"),
])
def test_case_identity_conflicts_abort_all_predictor_paths(tmp_path, artifact, field):
    from prediction.feature_extraction import BenchmarkIntegrityError, build_run_row, export_run_features

    run = _run(tmp_path)
    _case(run, "case", True, True)
    case = run / "case"
    (case / "knowledge_response.md").write_text("Inspect the pod")
    p = case / artifact
    payload = json.loads(p.read_text())
    payload[field] = "other_case"
    p.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="mismatch"):
        _parse_validated_runs(run)
    with pytest.raises(BenchmarkIntegrityError, match="mismatch"):
        build_run_row(case, tmp_path)
    output = tmp_path / "training.csv"
    with pytest.raises(BenchmarkIntegrityError, match="mismatch"):
        export_run_features([tmp_path], output)
    assert not output.exists()


@pytest.mark.parametrize("truth", [False, None])
def test_standalone_feature_export_rejects_outcome_disagreements(tmp_path, truth):
    from prediction.feature_extraction import BenchmarkIntegrityError, build_run_row

    run = _run(tmp_path)
    _case(run, "case", True, False if truth is False else True,
          "FAILED" if truth is None else None)
    case = run / "case"
    (case / "knowledge_response.md").write_text("Inspect the pod")
    with pytest.raises(BenchmarkIntegrityError, match="ground_truth_.*_mismatch"):
        build_run_row(case, tmp_path)


@pytest.mark.parametrize("value,expected", [(None, ""), ("bad", ""), (-1, ""), (float("nan"), ""), (0, 0.0), (2.5, 2.5)])
def test_run_row_duration_keeps_unknown_distinct_from_zero(tmp_path, value, expected):
    from prediction.feature_extraction import build_run_row

    run = _run(tmp_path)
    _case(run, "case", True, True)
    case = run / "case"
    (case / "knowledge_response.md").write_text("Inspect the pod")
    p = case / "summary.json"
    payload = json.loads(p.read_text())
    payload["duration_s"] = value
    p.write_text(json.dumps(payload))
    assert build_run_row(case, tmp_path)["duration_s"] == expected
