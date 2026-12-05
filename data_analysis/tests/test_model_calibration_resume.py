import argparse
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from data_analysis import run_model_calibration as calibration


def test_resume_retries_only_failed_requests_when_requested(tmp_path):
    registry = tmp_path / "registry.json"
    suite = tmp_path / "suite.json"
    registry.write_text(json.dumps({"models": [{"id": "test-model", "provider": "ollama", "calibration_enabled": True}]}))
    suite.write_text(json.dumps({"tasks": [{"id": "task-a"}]}))
    output = tmp_path / "campaign"
    args = argparse.Namespace(
        registry=registry, suite=suite, models=None, ollama_url="http://127.0.0.1:11437",
        output=output, repeats=1, context_tokens=8192, max_output_tokens=100,
        seed=1, timeout=10, dry_run=False, resume=False, retry_interrupted=False,
        retry_failed_requests=False,
    )
    def request(url, **kwargs):
        return {"models": [{"name": "test-model", "digest": "abc"}]} if url.endswith("/tags") else {"version": "v1"}
    def run_slot(**kwargs):
        status = "request_error" if kwargs["retry_index"] == 0 else "ok"
        return {"event": "attempt_finished", "slot_id": kwargs["slot_id"], "retry_index": kwargs["retry_index"],
                "status": status, "task_success": False, "tool_path_exact": False, "final_fields_match": False}
    summary = {"attempt_count": 1, "scheduled_attempts": 1, "task_success_count": 0, "request_error_count": 1}
    with patch.object(calibration, "LOCAL_ROOT", tmp_path), patch.object(calibration, "_parse_args", return_value=args), \
         patch.object(calibration, "_json_request", side_effect=request), patch.object(calibration, "_run_slot", side_effect=run_slot) as run, \
         patch.object(calibration, "_write_outputs"), patch.object(calibration, "_summary", return_value=summary):
        assert calibration.main() == 0
        args.resume = True
        assert calibration.main() == 0
        assert run.call_count == 1
        args.retry_failed_requests = True
        assert calibration.main() == 0
        assert run.call_count == 2
    events = [json.loads(line) for line in (output / "events.jsonl").read_text().splitlines()]
    assert [event["retry_index"] for event in events] == [0, 0, 1, 1]


def test_private_endpoint_and_exclusive_lock(tmp_path):
    assert calibration._validate_ollama_url("http://localhost:11437/") == "http://localhost:11437"
    for value in ("http://localhost:11434", "http://x@localhost:11437", "http://localhost:11437/?x=1"):
        with pytest.raises(SystemExit):
            calibration._validate_ollama_url(value)
    with calibration._exclusive_calibration_lock(tmp_path / "campaign"):
        with pytest.raises(SystemExit, match="holds the run lock"):
            with calibration._exclusive_calibration_lock(tmp_path / "campaign"):
                pass


def test_summary_counts_latest_slot_outcome_and_retains_retry_history():
    common = {"slot_id": "slot", "model": "m", "category": "state_grounding"}
    events = [
        {**common, "event": "attempt_started", "retry_index": 0},
        {**common, "event": "attempt_finished", "retry_index": 0, "status": "request_error"},
        {**common, "event": "attempt_started", "retry_index": 1},
        {**common, "event": "attempt_finished", "retry_index": 1, "status": "completed", "task_success": True},
    ]
    result = calibration._summary(events, {"campaign_id": "test"}, {"models": []})
    assert result["attempt_count"] == 2
    assert result["recorded_slot_count"] == 1
    assert result["retry_attempt_count"] == 1
    assert result["request_error_count"] == 0
    assert result["task_success_count"] == 1
    assert len(result["attempts"]) == 2
    events.append({**common, "event": "attempt_started", "retry_index": 2})
    interrupted = calibration._summary(events, {"campaign_id": "test"}, {"models": []})
    assert interrupted["recorded_slot_count"] == 0
    assert interrupted["task_success_count"] == 0
