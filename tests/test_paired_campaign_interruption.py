import hashlib
import json
import pytest

from data_analysis.run_paired_campaign import _attempt_run_dir, _recover_completed_attempt, _summary_attempt_result, _harness_hashes


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_recover_first_frozen_candidate_and_authorized_retry(tmp_path):
    case, model, pair = "case-a", "gpt-5-nano", "case-a__plan_001"
    plan = tmp_path / "plans" / case / "plan_001.txt"
    plan.parent.mkdir(parents=True)
    plan.write_text("frozen plan")
    write_json(plan.with_suffix(".txt.json"), {"test_name": case, "response_sha256": hashlib.sha256(plan.read_bytes()).hexdigest(), "prompt_sha256": "a" * 64})
    run_dir = _attempt_run_dir(tmp_path, pair, 0, model, 1)
    case_dir = run_dir / case
    summary = {"test_name": case, "technique": "allStepsAtOnce", "interrupted": False, "teardown_status": "passed", "status": "TIMEOUT", "ground_truth_configured": True, "ground_truth_after_debug_passed": False, "cost_recording_complete": False, "error_message": "Error asking question to debug agent: 'Timed Out'", "error_context": "debug_assistant_latest/debug_agents.py"}
    config = {"test_names": [case], "technique": "allStepsAtOnce", "jobs": 1, "teardown_after_run": True, "run_uuid": "test-run", "overrides": {"debug-agent.model": model}, "knowledge_response": {"mode": "replay", "artifact_path": str(plan.resolve())}}
    write_json(case_dir / "summary.json", summary)
    write_json(case_dir / "debug_prompt.meta.json", {"sha256": "b" * 64})
    write_json(run_dir / "run_config.json", config)
    fields = ("status", "verified", "ground_truth_passed", "ground_truth_after_debug_passed", "ground_truth_after_verification_passed", "ground_truth_integrity_match", "ground_truth_configured")
    write_json(run_dir / "aggregate.json", {"run_uuid": "test-run", "run_config": config, "tests": [{"name": case, **{field: summary.get(field) for field in fields}}]})
    progress = [{"event": event, "test_name": case, **({"exit_code": 1} if event == "run_end" else {})} for event in ("summary_written", "aggregate_written", "run_end")]
    (case_dir / "progress.log").write_text("".join(json.dumps(x) + "\n" for x in progress))
    started = {"attempt_key": f"{pair}__{model}", "pair_id": pair, "test_name": case, "debug_model": model, "candidate_order": [model], "candidate_order_index": 0, "mode": "replay", "run_dir": str(run_dir), "artifact_path": str(plan), "campaign_driver_sha256": "c" * 64}
    campaign = {"cases": [case], "debug_models": [model], "plan_replicates": 1, "candidate_order_by_pair": {pair: [model]}, "plan_source": "frozen_knowledge_agent_plans", "harness_sha256": _harness_hashes()}
    result = _recover_completed_attempt(started, root=tmp_path, config=campaign, retry_count=1, shared_knowledge_cost_for_pair=None, recovered_storage_free_bytes=123)
    assert result["mode"] == "replay"
    assert result["teardown_status"] == "passed"
    assert result["debug_agent_timed_out"] is True
    assert result["cost_recording_complete"] is False
    assert result["debug_cost"] is None
    assert result["effective_cost_with_shared_knowledge_call"] is None
    assert result["campaign_driver_sha256"] == "c" * 64
    assert result.get("gpu_memory") is None
    with pytest.raises(ValueError, match="runner output path"):
        _recover_completed_attempt(started, root=tmp_path, config=campaign, retry_count=0, shared_knowledge_cost_for_pair=None, recovered_storage_free_bytes=123)


def test_summary_result_keeps_unknown_shared_cost(tmp_path):
    summary = {"status": "PASS", "teardown_status": "passed", "cost_recording_complete": True, "metrics": {"api": {"cost": 0}, "debug": {"cost": 0.4}, "verification": {"cost": 0.1}}}
    result = _summary_attempt_result(summary, attempt_key="key", pair_id="pair", test_name="case", debug_model="gpt-5-nano", mode="replay", candidate_order=["gpt-5-nano"], candidate_order_index=0, exit_code=0, preflight_failed=False, run_dir=tmp_path, artifact_path=tmp_path / "plan.txt", storage_free_before_bytes=1, storage_free_after_bytes=1, shared_knowledge_cost_for_pair=None)
    assert result["debug_cost"] == 0.4
    assert result["verification_cost"] == 0.1
    assert result["effective_cost_with_shared_knowledge_call"] is None
    assert result["teardown_status"] == "passed"


def test_timeout_recovery_inherits_campaign_lock_and_selected_lane(tmp_path, monkeypatch):
    import data_analysis.run_paired_campaign as campaign
    captured = {}

    class FakeProcess:
        returncode = 0
        pid = 123

        def __init__(self, args, **kwargs):
            self.args = args
            captured.update(kwargs)
            captured["args"] = args

        def communicate(self, timeout):
            assert timeout == 240
            return 'KUBELLM_TIMEOUT_RECOVERY={"teardown_status":"passed"}\n', ""

    monkeypatch.setattr(campaign.subprocess, "Popen", FakeProcess)
    lane_path = tmp_path / "lane.json"
    recovery = campaign._recover_external_debug_timeout(tmp_path, "case-a", lane_path, 480.0, campaign_lock_fd=42)
    assert recovery["teardown_status"] == "passed"
    assert captured["pass_fds"] == (42,)
    assert str(lane_path) in captured["args"]


def test_model_summary_preserves_missing_latency_and_gpu_cost():
    from data_analysis.run_paired_campaign import _model_summary

    model = "gemma4:e4b-it-qat"
    attempts = [
        {"debug_model": model, "test_name": "case-a", "ground_truth_after_debug_passed": True,
         "attempt_wall_duration_s": 30.0, "debug_duration_s": 10.0,
         "cost_recording_complete": True, "effective_cost_with_shared_knowledge_call": 1.0},
        {"debug_model": model, "test_name": "case-b", "ground_truth_after_debug_passed": False,
         "attempt_wall_duration_s": None, "debug_duration_s": None,
         "cost_recording_complete": False, "effective_cost_with_shared_knowledge_call": None},
    ]
    assumptions = {"batch_rental": {"gpu_hourly_rate_usd": 2.0, "model_load_seconds": 5.0}}
    result = _model_summary(attempts, [model], gpu_cost_assumptions=assumptions)[0]
    assert result["mean_attempt_wall_duration_s"] == 30.0
    assert result["attempt_wall_duration_observations"] == 1
    assert result["mean_debug_duration_s"] == 10.0
    assert result["debug_duration_observations"] == 1
    assert result["batch_rental_gpu_cost_per_attempt"] is None
    assert result["total_effective_cost_with_shared_knowledge_call"] is None


@pytest.mark.parametrize("pricing_changes", [False, True])
def test_actual_campaign_records_normal_completed_attempt(tmp_path, monkeypatch, pricing_changes):
    import argparse
    import subprocess
    import data_analysis.run_paired_campaign as campaign

    monkeypatch.setattr(campaign, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(campaign, "RUNNER", tmp_path / "runner.py")
    monkeypatch.setattr(campaign, "match_pattern", lambda _: ["case-a"])
    monkeypatch.setattr(campaign, "_parse_models", lambda _: ["gpt-5-nano"])
    monkeypatch.setattr(campaign, "_task_hashes", lambda _: {})
    hashes = {"debug_assistant_latest/metrics_db.py": "a" * 64, "debug_assistant_latest/model_pricing.json": "b" * 64}
    monkeypatch.setattr(campaign, "_harness_hashes", lambda: dict(hashes))
    write_json(tmp_path / "debug_assistant_latest" / "model_pricing.json", {"gpt-5-nano": {"input_per_1k": 1, "output_per_1k": 1}})
    monkeypatch.setattr(campaign, "_sha256_file", lambda _: "a" * 64)
    monkeypatch.setattr(campaign, "_lane_fingerprint", lambda _: "lane")
    monkeypatch.setattr(campaign, "_disk_free_bytes", lambda _: 50_000_000_000)
    monkeypatch.setattr(campaign, "bootstrap_from_argv", lambda _: None)
    monkeypatch.setattr(campaign, "_ollama_model_revisions", lambda: [])
    monkeypatch.setattr(campaign, "_build_command", lambda **_: ["fake-runner"])
    monkeypatch.setattr(campaign, "_write_report", lambda *args: None)

    def run_candidate(command, run_dir, case, timeout, lock_fd):
        plan = tmp_path / ".local" / "campaign" / "plans" / case / "plan_001.txt"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text("captured plan")
        write_json(plan.with_suffix(".txt.json"), {"response_sha256": "a" * 64, "prompt_sha256": "b" * 64})
        write_json(run_dir / case / "debug_prompt.meta.json", {"sha256": "c" * 64})
        write_json(run_dir / case / "summary.json", {
            "status": "PASS", "teardown_status": "passed", "ground_truth_configured": True,
            "ground_truth_passed": True, "ground_truth_after_debug_passed": True,
            "ground_truth_after_verification_passed": True, "ground_truth_integrity_match": True,
            "verified": True, "metrics": {"api": {"cost": 0.3}, "debug": {"cost": 0.4}, "verification": {"cost": 0.1}},
        })
        if pricing_changes:
            hashes["debug_assistant_latest/model_pricing.json"] = "d" * 64
        return subprocess.CompletedProcess(command, 0), None

    monkeypatch.setattr(campaign, "_run_with_debug_phase_deadline", run_candidate)
    args = argparse.Namespace(
        cases="case-a", debug_models="gpt-5-nano", output_root=tmp_path / ".local" / "campaign",
        plan_replicates=1, pilot_storage=False, candidate_order_seed=1,
        shared_service_gpu_hourly_rate_usd=None, shared_service_reserved_gpu_hours=None,
        shared_service_expected_task_volume=None, batch_gpu_hourly_rate_usd=None,
        batch_model_load_seconds=0, ollama_url="http://127.0.0.1:11437",
        frozen_plans_dir=None, frozen_plan_source_root=None, lab_config=tmp_path / "lane.json",
        campaign_id="test", api_model="gpt-5-mini", verification_model="gpt-5-nano",
        dry_run=False, resume=False, resume_after_recovery=None, continue_after_provider_overload=False,
    )
    if pricing_changes:
        with pytest.raises(ValueError, match="pricing or harness fingerprint changed"):
            campaign._run_campaign_locked(args, None)
        records = [json.loads(line) for line in (args.output_root / "attempts.jsonl").read_text().splitlines()]
        assert [row["event"] for row in records] == ["attempt_started"]
        return
    assert campaign._run_campaign_locked(args, None) == 0
    records = [json.loads(line) for line in (args.output_root / "attempts.jsonl").read_text().splitlines()]
    result = records[-1]
    assert result["event"] == "attempt_finished"
    assert result["ground_truth_after_debug_passed"] is True
    assert result["teardown_status"] == "passed"
    assert result["effective_cost_with_shared_knowledge_call"] == pytest.approx(0.8)
    assert result["debug_prompt_sha256"] == "c" * 64


def test_missing_role_cost_marks_recording_incomplete(tmp_path):
    summary = {
        "status": "PASS",
        "teardown_status": "passed",
        "metrics": {"api": {"cost": 0.0}, "debug": {"cost": 0.4}, "verification": {}},
    }
    result = _summary_attempt_result(
        summary,
        attempt_key="key", pair_id="pair", test_name="case", debug_model="gpt-5-nano",
        mode="capture", candidate_order=["gpt-5-nano"], candidate_order_index=0,
        exit_code=0, preflight_failed=False, run_dir=tmp_path, artifact_path=tmp_path / "plan.txt",
        storage_free_before_bytes=1, storage_free_after_bytes=1, shared_knowledge_cost_for_pair=None,
    )
    assert result["cost_recording_complete"] is False
    assert result["api_cost"] is None
    assert result["debug_cost"] == 0.4
    assert result["verification_cost"] is None
    assert result["effective_cost_with_shared_knowledge_call"] is None


def test_partial_provider_cost_is_reported_without_claiming_complete(tmp_path):
    from data_analysis.run_paired_campaign import _write_report

    summary = {
        "status": "PASS", "teardown_status": "passed",
        "metrics": {"api": {"cost": 0.2}, "debug": {"cost": 0.4}, "verification": {}},
    }
    result = _summary_attempt_result(
        summary, attempt_key="pair__model", pair_id="case__plan_001", test_name="case",
        debug_model="gpt-5-nano", mode="capture", candidate_order=["gpt-5-nano"],
        candidate_order_index=0, exit_code=0, preflight_failed=False, run_dir=tmp_path,
        artifact_path=tmp_path / "plan.txt", storage_free_before_bytes=1,
        storage_free_after_bytes=1, shared_knowledge_cost_for_pair=None,
    )
    config = {"campaign_id": "test", "cases": ["case"], "plan_replicates": 1,
              "gpu_cost_assumptions": {}, "disk_guard": {"profile": "standard",
              "minimum_startup_free_bytes": 20_000_000_000,
              "minimum_before_attempt_free_bytes": 10_000_000_000,
              "maximum_scheduled_attempts": None}}
    _write_report(tmp_path, config, [result], ["gpt-5-nano"], None)
    report = json.loads((tmp_path / "campaign_report.json").read_text())
    assert report["recorded_provider_cost_usd"] == pytest.approx(0.6)
    assert report["recorded_provider_cost_complete"] is False
    assert report["modeled_selected_pipeline_cost_complete"] is False


def test_unpriced_hosted_model_cost_is_unknown_and_priced_roles_are_preserved(tmp_path):
    summary = {
        "status": "PASS", "teardown_status": "passed",
        "metrics": {
            "api": {"model": "gpt-5-mini", "cost": 0.2},
            "debug": {"model": "gpt-6.1-terra", "cost": 0.0, "input_tokens": 1000, "output_tokens": 100},
            "verification": {"model": "gpt-5-nano", "cost": 0.1},
        },
    }
    result = _summary_attempt_result(
        summary, attempt_key="key", pair_id="pair", test_name="case", debug_model="gpt-6.1-terra",
        mode="capture", candidate_order=["gpt-6.1-terra"], candidate_order_index=0,
        exit_code=0, preflight_failed=False, run_dir=tmp_path, artifact_path=tmp_path / "plan.txt",
        storage_free_before_bytes=1, storage_free_after_bytes=1, shared_knowledge_cost_for_pair=None,
    )
    assert result["api_cost"] == 0.2
    assert result["debug_cost"] is None
    assert result["verification_cost"] == 0.1
    assert result["unpriced_model_roles"] == ["debug"]
    assert result["cost_recording_complete"] is False
    assert result["effective_cost_with_shared_knowledge_call"] is None


def test_recovery_rejects_legacy_or_changed_pricing_before_reading_results(tmp_path, monkeypatch):
    import data_analysis.run_paired_campaign as campaign

    hashes = {"debug_assistant_latest/metrics_db.py": "a" * 64, "debug_assistant_latest/model_pricing.json": "b" * 64}
    monkeypatch.setattr(campaign, "_harness_hashes", lambda: dict(hashes))
    args = dict(root=tmp_path, shared_knowledge_cost_for_pair=None, recovered_storage_free_bytes=10)
    with pytest.raises(ValueError, match="lacks the original pricing and metrics fingerprints"):
        campaign._recover_completed_attempt({}, config={}, **args)
    expected = {"harness_sha256": dict(hashes)}
    hashes["debug_assistant_latest/model_pricing.json"] = "c" * 64
    with pytest.raises(ValueError, match="pricing or harness fingerprint changed"):
        campaign._recover_completed_attempt({}, config=expected, **args)


def test_unknown_model_zero_cost_is_not_treated_as_priced(tmp_path):
    summary = {"metrics": {"api": {"cost": 0.0}, "debug": {"model": "gpt-6.1-terra", "cost": 0.0}, "verification": {"model": "gpt-5-nano", "cost": 0.1}}}
    result = _summary_attempt_result(summary, attempt_key="k", pair_id="p", test_name="c", debug_model="gpt-6.1-terra", mode="capture", candidate_order=["gpt-6.1-terra"], candidate_order_index=0, exit_code=0, preflight_failed=False, run_dir=tmp_path, artifact_path=tmp_path / "plan.txt", storage_free_before_bytes=1, storage_free_after_bytes=1, shared_knowledge_cost_for_pair=None)
    assert result["api_cost"] is None
    assert result["debug_cost"] is None
    assert result["verification_cost"] == 0.1
    assert result["cost_recording_complete"] is False


def test_harness_detects_pricing_file_changes(tmp_path, monkeypatch):
    import data_analysis.run_paired_campaign as campaign

    paths = campaign._harness_hashes()
    assert "debug_assistant_latest/metrics_db.py" in paths
    assert "debug_assistant_latest/model_pricing.json" in paths
    for path in paths:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("original")
    monkeypatch.setattr(campaign, "REPO_ROOT", tmp_path)
    config = {"harness_sha256": campaign._harness_hashes()}
    campaign._validate_harness_fingerprint(config)
    (tmp_path / "debug_assistant_latest/model_pricing.json").write_text("changed")
    with pytest.raises(ValueError, match="pricing or harness fingerprint changed"):
        campaign._validate_harness_fingerprint(config)
