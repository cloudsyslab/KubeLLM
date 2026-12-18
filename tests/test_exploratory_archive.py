import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("archive_run", ROOT / "scripts/archive_exploratory_run.py")
archive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)
spec = importlib.util.spec_from_file_location("analyze", ROOT / "data_analysis/analyze.py")
analyze = importlib.util.module_from_spec(spec)
spec.loader.exec_module(analyze)


def fixture(tmp_path):
    source = tmp_path / "raw"
    case = source / "wrong_port"
    case.mkdir(parents=True)
    values = {
        "run_config.json": {"run_id": "2026-09-28T11-48-23", "technique": "stepByStep",
                            "test_names": ["wrong_port"], "rag_api_url": "PRIVATE"},
        "provenance.json": {"git_commit": "a" * 40, "git_dirty": True, "environment": "PRIVATE"},
        "run_control.json": {
            "status": "stopped_cleanup_failure",
            "stop_reason": "PRIVATE path / secret token",
            "planned_count": 2,
            "completed_count": 1,
            "planned_test_names": ["wrong_port", "wrong_interface"],
            "completed_test_names": ["wrong_port"],
            "in_progress_test_names": [],
            "unstarted_test_names": ["wrong_interface"],
            "updated_at": "2026-09-28T11:48:23",
        },
        "wrong_port/summary.json": {"test_name": "wrong_port", "status": "TIMEOUT", "ground_truth_passed": False,
                                    "verified": None, "error_message": "PRIVATE",
                                    "teardown_status": "failed", "teardown_error": "PRIVATE",
                                    "teardown_recoveries": ["case_manifest_delete_timeout_confirmed"],
                                    "interrupted": True,
                                    "metrics": {"api": {"cost": 0.12, "secret": "PRIVATE"}}},
        "wrong_port/ground_truth.json": {
            "test_name": "wrong_port", "passed": False,
            "checks": [{"name": "service_ready", "status": "FAIL", "attempts": 2,
                        "duration_ms": 100, "cmd": "PRIVATE", "expected": "PRIVATE",
                        "actual": "PRIVATE", "description": "PRIVATE", "error": "PRIVATE"}],
            "summary": {"PASS": 0, "FAIL": 1, "ERROR": 0, "SKIP": 0},
            "ground_truth_schema_sha256": "b" * 64,
        },
        "wrong_port/verification_report.meta.json": {
            "verification_status": False, "content_sha256": "c" * 64,
            "content_length": 123, "private": "PRIVATE",
        },
        "wrong_port/config_effective.json": {
            "test-name": "wrong_port",
            "api-agent": {"model": "gpt-5-mini", "temperature": 0.1, "key": "PRIVATE"},
        },
        "wrong_port/knowledge_execution.json": {
            "execution": {"status": "completed", "completed_action_count": 1,
                          "actions": [{"status": "completed", "command": "PRIVATE", "stdout": "PRIVATE"}]}},
    }
    for path, value in values.items():
        (source / path).write_text(json.dumps(value))
    (case / "verification_report.txt").write_text("PRIVATE")
    return source


def test_export_preserves_outcomes_without_secrets_or_default_discovery(tmp_path):
    source = fixture(tmp_path)
    destination = tmp_path / "exports" / "run"
    archive.archive_run(source, destination, {"gpt-5-mini"})
    serialized = "".join(p.read_text() for p in destination.rglob("*.json"))
    assert "PRIVATE" not in serialized
    summary = json.loads((destination / "wrong_port/summary.json").read_text())
    assert summary["status"] == "TIMEOUT"  # Historical labels are not repaired.
    assert summary["ground_truth_passed"] is False
    assert "verified" not in summary  # Unknown is never converted into success/failure.
    assert summary["teardown_status"] == "failed"
    assert summary["teardown_recoveries"] == ["case_manifest_delete_timeout_confirmed"]
    assert summary["interrupted"] is True
    assert summary["metrics"]["api"]["cost"] == 0.12
    ground_truth = json.loads((destination / "wrong_port/ground_truth.json").read_text())
    assert ground_truth == {
        "checks": [{"attempts": 2, "duration_ms": 100, "name": "service_ready", "status": "FAIL"}],
        "ground_truth_schema_sha256": "b" * 64,
        "passed": False,
        "summary": {"ERROR": 0, "FAIL": 1, "PASS": 0, "SKIP": 0},
    }
    verifier = json.loads((destination / "wrong_port/verification_report.meta.json").read_text())
    assert verifier == {"content_length": 123, "content_sha256": "c" * 64,
                        "verification_status": False}
    effective = json.loads((destination / "wrong_port/config_effective.json").read_text())
    assert effective == {"api-agent": {"model": "gpt-5-mini", "temperature": 0.1}}
    control = json.loads((destination / "run_control.json").read_text())
    assert control["status"] == "stopped_cleanup_failure"
    assert control["stop_reason"] == "cleanup_failure"
    assert control["completed_test_names"] == ["wrong_port"]
    assert json.loads((destination / "provenance.archived.json").read_text())["git_dirty"] is True
    assert list(analyze.iter_run_dirs(destination.parent)) == []
    with pytest.raises(FileExistsError):
        archive.archive_run(source, destination, {"gpt-5-mini"})


def test_unreviewed_model_and_symlink_fail_before_writing(tmp_path):
    source = fixture(tmp_path)
    destination = tmp_path / "export"
    with pytest.raises(ValueError, match="Unreviewed model"):
        archive.archive_run(source, destination, set())
    assert not destination.exists()
    (source / "wrong_port/summary.json").unlink()
    (source / "wrong_port/summary.json").symlink_to(source / "run_config.json")
    with pytest.raises(ValueError, match="linked"):
        archive.archive_run(source, destination, {"gpt-5-mini"})
    assert not destination.exists()


def test_all_exploratory_evidence_stays_excluded():
    assert list(analyze.iter_run_dirs(ROOT / "data/exploratory")) == []


def test_inspector_projects_ground_truth_and_verification_without_free_text(tmp_path):
    source = fixture(tmp_path)
    inspected = archive.reader.inspect(source)
    serialized = json.dumps(inspected)
    assert "PRIVATE" not in serialized
    assert "service_ready" in serialized
    assert "verification_report.meta.json" in inspected["allowed_names"]


def test_archived_runs_require_explicit_opt_in_and_preserve_unknowns(tmp_path):
    source = fixture(tmp_path)
    destination = tmp_path / "export" / "run"
    archive.archive_run(source, destination, {"gpt-5-mini"})
    assert list(analyze.iter_run_dirs(destination.parent)) == []
    records, issues = analyze.parse(destination.parent, include_archived=True)
    assert len(records) == 1
    assert records.iloc[0]["ground_truth_passed"] == False
    assert records.iloc[0]["verified"] is None
    assert records.iloc[0]["total_cost"] is None
    assert "test_name_path_mismatch" not in set(issues.code)
    assert "ground_truth_test_mismatch" not in set(issues.code)
    assert "effective_config_test_mismatch" not in set(issues.code)
    assert "missing_required_artifact" not in set(issues.loc[issues.path.str.endswith("verification_report.txt"), "code"])

    summary_path = destination / "wrong_port" / "summary.json"
    summary = json.loads(summary_path.read_text())
    summary.pop("ground_truth_passed")
    summary_path.write_text(json.dumps(summary))
    records, _ = analyze.parse(destination.parent, include_archived=True)
    assert records.iloc[0]["ground_truth_passed"] is None


def test_archive_detects_conflicting_ground_truth(tmp_path):
    source = fixture(tmp_path)
    destination = tmp_path / "export" / "run"
    archive.archive_run(source, destination, {"gpt-5-mini"})
    gt_path = destination / "wrong_port" / "ground_truth.json"
    gt = json.loads(gt_path.read_text())
    gt["passed"] = True
    gt_path.write_text(json.dumps(gt))
    _, issues = analyze.parse(destination.parent, include_archived=True)
    assert "ground_truth_outcome_mismatch" in set(issues.code)


def test_reporter_summarizes_sanitized_export_without_raw_prose(tmp_path):
    import subprocess
    import sys

    source = fixture(tmp_path)
    destination = tmp_path / "export" / "run"
    archive.archive_run(source, destination, {"gpt-5-mini"})
    out = tmp_path / "report.md"
    reporter = ROOT / ".agents/skills/kubellm-benchmarks/scripts/summarize_run.py"
    result = subprocess.run([sys.executable, str(reporter), str(destination.parent), "--output", str(out)],
                            text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
    text = out.read_text()
    assert "Ground-Truth successes: 0/1" in text
    assert "Ground Truth unavailable: 0" in text
    assert "Missing verifier verdicts: 1" in text
    assert "PRIVATE" not in text
    assert "missing_required_artifact" not in text or "verification_report.txt" not in text
    assert list(analyze.iter_run_dirs(destination.parent)) == []
