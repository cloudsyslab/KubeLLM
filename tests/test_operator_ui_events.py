from __future__ import annotations

import json
from pathlib import Path

from operator_ui import config, jobs
from operator_ui.events import ProgressLogTail, project_progress
from operator_ui import worker


def _isolated_jobs(monkeypatch, tmp_path):
    state = tmp_path / "operator-state"
    monkeypatch.setattr(config, "STATE", state)
    monkeypatch.setattr(config, "JOBS_DIR", state / "jobs")
    monkeypatch.setattr(jobs, "STATE", state)
    monkeypatch.setattr(jobs, "JOBS_DIR", state / "jobs")
    monkeypatch.setattr(jobs, "DB_PATH", state / "operator.sqlite3")
    monkeypatch.setenv("KUBELLM_LAB_CONFIG", str(tmp_path / "lane-selector.json"))


def test_job_events_have_stable_order_and_last_event_replay(monkeypatch, tmp_path):
    _isolated_jobs(monkeypatch, tmp_path)
    job = jobs.create_job("campaign", {"cases": ["wrong_port"]}, total=1)
    first = jobs.add_event(job["id"], {
        "t": 1.25, "attempt": 0, "phase": "setup", "source": "runner",
        "level": "info", "text": "Attempt started.",
    })
    second = jobs.add_event(job["id"], {
        "t": 2.5, "attempt": 0, "phase": "debug", "source": "debug",
        "level": "command", "text": "$ kubectl get pods",
    })

    assert first and second
    assert first["id"] == 1 and second["id"] == 2
    replayed_second = {**second, "text": "Command started."}
    assert jobs.events_after(job["id"], 0) == [first, replayed_second]
    assert jobs.events_after(job["id"], 1) == [replayed_second]
    assert not jobs.job_is_terminal(job["id"])

    safe = jobs.add_event(job["id"], {
        "t": 3, "attempt": 0, "phase": "debug", "source": "debug",
        "level": "output", "text": "Authorization: Bearer abcdefghijklmnop",
        "prompt": "private prompt",
    })
    assert safe == {
        "id": 3, "t": 3.0, "attempt": 0, "phase": "debug", "source": "debug",
        "level": "output", "text": "Authorization: Bearer <redacted>",
    }
    try:
        jobs.add_event(job["id"], {**safe, "phase": ["invalid"]})
    except ValueError:
        pass
    else:
        raise AssertionError("invalid event fields must be rejected")

    jobs.update_job(job["id"], status="completed", finished_at=jobs.now())
    assert jobs.job_is_terminal(job["id"])
    assert jobs.add_event("0" * 32, {
        "t": 0, "attempt": 0, "phase": "setup", "source": "runner",
        "level": "info", "text": "not stored",
    }) is None


def test_progress_projection_is_allowlisted_bounded_and_redacted():
    command = project_progress({
        "event": "tool_start",
        "phase": "debug",
        "pid": 1234,
        "cwd": "/private/path",
        "command": "kubectl get pods --token actual-token-value",
        "prompt": "private prompt that must never be serialized",
    }, attempt=2, elapsed_s=3.14159)
    output = project_progress({
        "event": "tool_end",
        "phase": "verification",
        "exit_code": 0,
        "stdout_preview": "OPENAI_API_KEY=sk-very-secret-token-value and status ok",
        "arbitrary": {"private": "value"},
    }, attempt=2, elapsed_s=4)

    assert command == {
        "t": 3.142,
        "attempt": 2,
        "phase": "debug",
        "source": "kubectl",
        "level": "command",
        "text": "Command started.",
    }
    assert output is not None
    assert output["phase"] == "verify" and output["source"] == "verifier"
    assert output["text"] == "Command completed · exit 0"
    assert "status ok" not in output["text"]
    assert "sk-very-secret-token-value" not in json.dumps([command, output])
    assert "private prompt" not in json.dumps([command, output])
    assert "private/path" not in json.dumps([command, output])
    assert project_progress({"event": "prompt_captured", "prompt": "never"}, attempt=0, elapsed_s=0) is None


def test_progress_never_stores_or_replays_arbitrary_shell_arguments(monkeypatch, tmp_path):
    _isolated_jobs(monkeypatch, tmp_path)
    job = jobs.create_job("campaign", {"cases": ["wrong_port"]}, total=1)
    secret = "example-value-123"
    command = f'''kubectl create secret generic demo --from-literal=config='{{"password":"{secret}"}}' '''
    for raw in [
        {"event": "tool_start", "command": command},
        {"event": "phase_heartbeat", "last_command": command, "elapsed_s": 10},
        {"event": "tool_blocked", "reason": command},
        {"event": "tool_blocked_threshold", "reason": command},
        {"event": "test_start", "test_name": secret, "technique": secret},
        {"event": "run_end", "status": secret},
    ]:
        event = project_progress({**raw, "phase": "debug"}, attempt=0, elapsed_s=1)
        assert event is not None
        assert secret not in json.dumps(event)
        jobs.add_event(job["id"], event)
    # Historical rows are protected at replay even though they remain private on disk.
    jobs.add_event(job["id"], {"t": 2, "attempt": 0, "phase": "debug", "source": "kubectl", "level": "command", "text": f"$ {command}"})
    jobs.add_event(job["id"], {"t": 3, "attempt": 0, "phase": "debug", "source": "debug", "level": "info", "text": f"Debug active · 10s · {command}"})
    replay = jobs.events_after(job["id"])
    assert secret not in json.dumps(replay)
    assert replay[-2]["text"] == "Command started."
    assert replay[-1]["text"] == "Debug active · 10s"


def test_ground_truth_and_teardown_keep_distinct_status_signals():
    failed_truth = project_progress({
        "event": "ground_truth_checkpoint_end", "stage": "after_verification",
        "passed": False, "summary": "deployment check failed",
    }, attempt=0, elapsed_s=42)
    completed = project_progress({
        "event": "test_end", "status": "FAIL", "success": False,
        "verified": False, "teardown_status": "passed", "duration_s": 44,
    }, attempt=0, elapsed_s=45)

    assert failed_truth and failed_truth["phase"] == "truth" and failed_truth["level"] == "fail"
    assert completed and completed["phase"] == "teardown" and completed["level"] == "info"
    assert "Teardown completed" in completed["text"]
    assert "Ground Truth" not in completed["text"]
    skipped = project_progress({"event": "test_end", "status": "ERROR", "teardown_status": "not_run"}, attempt=0, elapsed_s=46)
    assert skipped and skipped["phase"] == "teardown"
    assert skipped["text"] == "Teardown did not run because the fixture did not start."


def test_progress_tail_waits_for_complete_lines_and_does_not_repeat(tmp_path):
    path = tmp_path / "progress.log"
    tail = ProgressLogTail(path)
    first = {"event": "phase_start", "phase": "debug"}
    second = {"event": "phase_end", "phase": "debug", "status": "ok"}
    path.write_bytes((json.dumps(first) + "\n{" + '"event":"phase_end"').encode())

    assert tail.read_new() == [first]
    assert tail.read_new() == []

    with path.open("ab") as stream:
        stream.write(b',"phase":"debug","status":"ok"}\n')
    assert tail.read_new() == [second]
    assert tail.read_new() == []


def test_progress_tail_discards_oversized_records_until_the_next_line(tmp_path):
    path = tmp_path / "progress.log"
    tail = ProgressLogTail(path)
    valid = {"event": "phase_start", "phase": "setup"}
    path.write_bytes(b"{" + b"x" * (256 * 1024) + b"\n" + (json.dumps(valid) + "\n").encode())

    assert tail.read_new() == [valid]


def test_worker_persists_progress_events_once(monkeypatch, tmp_path):
    _isolated_jobs(monkeypatch, tmp_path)
    job = jobs.create_job("campaign", {"cases": ["wrong_port"]}, total=1)
    progress = tmp_path / "attempt" / "progress.log"
    progress.parent.mkdir()
    progress.write_text(
        json.dumps({"event": "phase_start", "phase": "debug"}) + "\n"
        + json.dumps({"event": "tool_start", "phase": "debug", "command": "kubectl get pods"}) + "\n",
        encoding="utf-8",
    )

    class Process:
        calls = 0

        def poll(self):
            self.calls += 1
            return None if self.calls == 1 else 0

    monkeypatch.setattr(worker.time, "sleep", lambda _seconds: None)
    result = worker._wait_for_runner(Process(), progress, job["id"], 0, worker.time.monotonic())
    records = jobs.events_after(job["id"])

    assert result == 0
    assert len(records) == 2
    assert [event["id"] for event in records] == [1, 2]
    assert [event["level"] for event in records] == ["info", "command"]


def test_worker_drains_large_final_progress_backlog(monkeypatch, tmp_path):
    _isolated_jobs(monkeypatch, tmp_path)
    job = jobs.create_job("campaign", {"cases": ["wrong_port"]}, total=1)
    progress = tmp_path / "progress.log"
    records = [{"event": "phase_start", "phase": "debug", "padding": "x" * 200_000} for _ in range(20)]
    records.append({"event": "test_end", "status": "PASS", "teardown_status": "passed"})
    progress.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")

    class Exited:
        def poll(self):
            return 0

    assert worker._wait_for_runner(Exited(), progress, job["id"], 0, worker.time.monotonic()) == 0
    events = jobs.events_after(job["id"])
    assert len(events) == 21
    assert events[-1]["text"] == "Teardown completed."


def test_campaign_persists_runner_case_progress(monkeypatch, tmp_path):
    _isolated_jobs(monkeypatch, tmp_path)
    monkeypatch.setattr(worker, "JOBS_DIR", config.JOBS_DIR)
    monkeypatch.setattr(worker, "_readiness_fresh", lambda: True)
    monkeypatch.setattr(worker, "_start_health_sampler", lambda *_args: None)
    monkeypatch.setattr(worker, "_stop_health_sampler", lambda *_args: None)
    monkeypatch.setattr(worker, "_report_attempt", lambda *_args: None)
    monkeypatch.setattr(worker, "safe_campaign_attempts", lambda _paths: [])
    monkeypatch.setattr(worker.time, "sleep", lambda _seconds: None)

    class Runner:
        def __init__(self, command, **_kwargs):
            output_dir = Path(command[command.index("--output-dir") + 1])
            case = command[command.index("--technique") + 2]
            self.progress = output_dir / case / "progress.log"
            self.progress.parent.mkdir()
            self.progress.write_text(
                json.dumps({"event": "phase_start", "phase": "debug"}) + "\n",
                encoding="utf-8",
            )
            self.polls = 0

        def poll(self):
            self.polls += 1
            if self.polls == 1:
                with self.progress.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps({"event": "ground_truth_checkpoint_end", "passed": False}) + "\n")
                    stream.write(json.dumps({"event": "test_end", "status": "FAIL", "teardown_status": "passed"}) + "\n")
                return None
            return 0

    monkeypatch.setattr(worker.subprocess, "Popen", Runner)
    campaign = {
        "cases": ["wrong_port"], "debug_models": ["debug-test-model"],
        "techniques": ["allStepsAtOnce"], "repetitions": 1,
        "api_model": None, "verification_model": None,
    }
    job = jobs.create_job("campaign", campaign, total=1)

    worker._run_campaign(job["id"], campaign, config.JOBS_DIR / job["id"])

    events = jobs.events_after(job["id"])
    assert [event["id"] for event in events] == list(range(1, 6))
    assert [(event["phase"], event["level"]) for event in events] == [
        ("setup", "info"), ("debug", "info"), ("truth", "fail"),
        ("teardown", "info"), ("teardown", "info"),
    ]
    assert events[2]["text"] == "Ground Truth: FAIL"
    assert events[3]["text"] == "Teardown completed."
