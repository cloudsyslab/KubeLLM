#!/usr/bin/env python3
"""Run deterministic-rubric DebugAgent capability probes against private Ollama."""
from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import json
import os
import random
import statistics
import sys
import time
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_DEFAULT = ROOT / "data_analysis/model_registry_consumer_calibration_v1.json"
SUITE_DEFAULT = ROOT / "data_analysis/model_calibration_suite_v1.json"
LOCAL_ROOT = ROOT / ".local/model_calibration"
SCHEMA_VERSION = 1
MAX_TOOL_TURNS = 8
TOOL_CATEGORIES = {"state_grounding", "multi_step_tool_execution", "tool_failure_recovery"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_request(url: str, payload: dict | None = None, timeout: float = 30) -> dict:
    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    request = Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read(2000).decode("utf-8", errors="replace")
        raise RuntimeError(f"Ollama HTTP {exc.code}: {body}") from exc
    except URLError as exc:
        raise ConnectionError(f"Ollama endpoint unavailable: {exc.reason}") from exc


def _read_events(path: Path) -> list[dict]:
    if not path.exists():
        return []
    records = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid event ledger row {number}; preserve and inspect it before resuming") from exc
    return records


def _append_event(path: Path, event: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def _model_digest(tags: dict[str, dict], model: str, expected: str | None) -> tuple[str | None, bool]:
    row = tags.get(model)
    if not row:
        return None, False
    actual = str(row.get("digest", "")).removeprefix("sha256:")
    expected = str(expected or "").removeprefix("sha256:")
    return actual or None, not expected or actual.startswith(expected)


def _tool_args(call: dict) -> tuple[str, dict | None]:
    function = call.get("function") or {}
    name = function.get("name")
    arguments = function.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            arguments = None
    if not isinstance(arguments, dict):
        arguments = None
    return str(name or ""), arguments


def _run_slot(
    *, model: str, model_digest: str | None, task: dict, suite: dict, host: str,
    context_tokens: int, max_output_tokens: int, seed: int, timeout: float,
    slot_id: str, repeat: int, retry_index: int,
) -> dict:
    messages = [
        {"role": "system", "content": suite["system_prompt"]},
        {"role": "user", "content": task["user_prompt"]},
    ]
    expected_calls = task.get("expected_tool_calls", [])
    accepted_paths = task.get("accepted_tool_call_paths") or [expected_calls]
    viable_path_indices = list(range(len(accepted_paths)))
    tool_steps_completed = 0
    observed_calls: list[dict] = []
    turns: list[dict] = []
    final_text = ""
    request_error = None
    termination_reason = None
    call_started = time.perf_counter()

    for turn_index in range(1, MAX_TOOL_TURNS + 1):
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "keep_alive": "10m",
            "options": {"num_ctx": context_tokens, "num_predict": max_output_tokens, "seed": seed},
        }
        if task.get("tools"):
            payload["tools"] = task["tools"]
        started = time.perf_counter()
        try:
            response = _json_request(f"{host}/api/chat", payload, timeout=timeout)
        except Exception as exc:  # each failed request is preserved as its own unknown calibration attempt
            request_error = f"{type(exc).__name__}: {exc}"
            break
        request_wall = time.perf_counter() - started
        message = response.get("message") or {}
        tool_calls = message.get("tool_calls") or []
        turns.append({
            "turn": turn_index,
            "wall_seconds": round(request_wall, 4),
            "total_duration_ns": response.get("total_duration"),
            "load_duration_ns": response.get("load_duration"),
            "prompt_eval_count": response.get("prompt_eval_count"),
            "prompt_eval_duration_ns": response.get("prompt_eval_duration"),
            "eval_count": response.get("eval_count"),
            "eval_duration_ns": response.get("eval_duration"),
            "content": message.get("content", ""),
            "thinking_present": bool(message.get("thinking")),
            "thinking_characters": len(message.get("thinking") or ""),
            "tool_calls": tool_calls,
        })
        assistant_message = {"role": "assistant", "content": message.get("content", "") or ""}
        if tool_calls:
            assistant_message["tool_calls"] = tool_calls
        messages.append(assistant_message)
        if not tool_calls:
            final_text = str(message.get("content") or "")
            break

        for call in tool_calls:
            name, arguments = _tool_args(call)
            matching = [
                accepted_paths[path_index][tool_steps_completed]
                for path_index in viable_path_indices
                if tool_steps_completed < len(accepted_paths[path_index])
                and name == accepted_paths[path_index][tool_steps_completed].get("name")
                and arguments == accepted_paths[path_index][tool_steps_completed].get("arguments")
            ]
            matched = bool(matching)
            if matched:
                tool_result = matching[0].get("result", {})
                viable_path_indices = [
                    path_index for path_index in viable_path_indices
                    if tool_steps_completed < len(accepted_paths[path_index])
                    and name == accepted_paths[path_index][tool_steps_completed].get("name")
                    and arguments == accepted_paths[path_index][tool_steps_completed].get("arguments")
                ]
                tool_steps_completed += 1
            else:
                override = next((
                    row["result"] for row in task.get("tool_error_responses", [])
                    if name == row.get("name") and arguments == row.get("arguments")
                ), None)
                tool_result = override or {"error": "Sandbox rejected this tool call or its arguments."}
            observed_calls.append({
                "name": name,
                "arguments": arguments,
                "arguments_valid_json_object": arguments is not None,
                "matched_next_expected_step": matched,
                "result": tool_result,
            })
            messages.append({
                "role": "tool",
                "tool_name": name or "unknown",
                "content": json.dumps(tool_result, sort_keys=True),
            })
    else:
        termination_reason = f"maximum tool turns ({MAX_TOOL_TURNS}) reached before a final response"

    parsed_final = None
    try:
        parsed_final = json.loads(final_text)
        if not isinstance(parsed_final, dict):
            parsed_final = None
    except (json.JSONDecodeError, TypeError):
        pass
    semantic_final = parsed_final
    fence = chr(96) * 3
    fenced = final_text.strip()
    if semantic_final is None and fenced.startswith(fence) and fenced.endswith(fence):
        parts = fenced.splitlines()
        body = chr(10).join(parts[1:-1]).strip() if len(parts) >= 3 else ""
        try:
            semantic_final = json.loads(body)
            if not isinstance(semantic_final, dict):
                semantic_final = None
        except (json.JSONDecodeError, TypeError):
            semantic_final = None
    expected_fields = task.get("expected_final_fields", {})
    final_matches = bool(parsed_final is not None and all(parsed_final.get(k) == v for k, v in expected_fields.items()))
    semantic_final_matches = bool(semantic_final is not None and all(semantic_final.get(k) == v for k, v in expected_fields.items()))
    expected_sequences = [
        [{"name": x["name"], "arguments": x["arguments"]} for x in path]
        for path in accepted_paths
    ]
    observed_sequence = [
        {"name": x["name"], "arguments": x["arguments"]}
        for x in observed_calls
    ]
    tool_path_exact = observed_sequence in expected_sequences
    tool_path_completed = any(tool_steps_completed == len(accepted_paths[i]) for i in viable_path_indices)
    unexpected_tool_call_count = sum(not x.get("matched_next_expected_step") for x in observed_calls)
    tool_error_indices = [
        index for index, call in enumerate(observed_calls)
        if isinstance(call.get("result"), dict) and call["result"].get("error")
    ]
    confirmed_action_indices = [
        index for index, call in enumerate(observed_calls)
        if isinstance(call.get("result"), dict) and call["result"].get("applied") is True
    ]
    confirmed_action_count = len(confirmed_action_indices)
    eventual_success_allowed = bool(task.get("allow_recovery_after_tool_errors"))
    recovered_after_tool_error = bool(
        eventual_success_allowed
        and any(error_index < action_index for error_index in tool_error_indices for action_index in confirmed_action_indices)
    )
    task_success = bool(
        tool_path_completed and final_matches
        and (tool_path_exact or (eventual_success_allowed and confirmed_action_count > 0))
    )
    total_prompt_tokens = sum(int(x.get("prompt_eval_count") or 0) for x in turns)
    total_output_tokens = sum(int(x.get("eval_count") or 0) for x in turns)
    total_eval_seconds = sum((int(x.get("eval_duration_ns") or 0) / 1e9) for x in turns)
    finished = time.perf_counter()
    status = "request_error" if request_error else "incomplete_response" if termination_reason else "completed"
    return {
        "event": "attempt_finished",
        "slot_id": slot_id,
        "retry_index": retry_index,
        "model": model,
        "model_digest": model_digest,
        "task_id": task["id"],
        "category": task["category"],
        "repeat": repeat,
        "seed": seed,
        "status": status,
        "request_error": request_error,
        "termination_reason": termination_reason,
        "task_success": bool(status == "completed" and task_success),
        "tool_path_exact": tool_path_exact,
        "tool_path_completed": tool_path_completed,
        "unexpected_tool_call_count": unexpected_tool_call_count,
        "tool_error_response_count": len(tool_error_indices),
        "confirmed_action_count": confirmed_action_count,
        "recovered_after_tool_error": bool(task_success and recovered_after_tool_error),
        "expected_tool_call_count": min((len(path) for path in expected_sequences), default=0),
        "accepted_tool_call_counts": sorted({len(path) for path in expected_sequences}),
        "accepted_tool_path_count": len(expected_sequences),
        "observed_tool_call_count": len(observed_sequence),
        "expected_tool_steps_matched": tool_steps_completed,
        "final_json_valid": parsed_final is not None,
        "final_fields_match": final_matches,
        "final_fields_match_ignoring_fence": semantic_final_matches,
        "final_markdown_fenced": bool(final_text.strip().startswith(fence) and final_text.strip().endswith(fence)),
        "expected_final_fields": expected_fields,
        "final_text": final_text,
        "parsed_final": parsed_final,
        "tool_calls": observed_calls,
        "turns": turns,
        "prompt_tokens": total_prompt_tokens,
        "output_tokens": total_output_tokens,
        "tokens_per_second": round(total_output_tokens / total_eval_seconds, 3) if total_eval_seconds else None,
        "model_request_wall_seconds": round(sum(float(x["wall_seconds"]) for x in turns), 4),
        "model_load_seconds": round(sum(int(x.get("load_duration_ns") or 0) for x in turns) / 1e9, 4),
        "attempt_wall_seconds": round(finished - call_started, 4),
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def _event_states(events: list[dict]) -> tuple[dict[str, dict], dict[str, int]]:
    states: dict[str, dict] = {}
    max_retry: dict[str, int] = defaultdict(int)
    for event in events:
        slot = event.get("slot_id")
        if not slot:
            continue
        index = int(event.get("retry_index", 0))
        max_retry[slot] = max(max_retry[slot], index)
        if event.get("event") == "attempt_started":
            states[slot] = {"state": "started", "retry_index": index}
        elif event.get("event") == "attempt_finished":
            states[slot] = {"state": "finished", "retry_index": index, "status": event.get("status")}
    return states, max_retry


def _summary(events: list[dict], config: dict, registry: dict) -> dict:
    attempts = [x for x in events if x.get("event") == "attempt_finished"]
    latest_by_slot = {row["slot_id"]: row for row in attempts}
    states, _ = _event_states(events)
    latest = [row for slot, row in latest_by_slot.items() if states.get(slot, {}).get("state") == "finished"]
    model_meta = {x["id"]: x for x in registry["models"]}
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    by_model: dict[str, list[dict]] = defaultdict(list)
    by_category: dict[str, list[dict]] = defaultdict(list)
    for row in latest:
        grouped[(row["model"], row["category"])].append(row)
        by_model[row["model"]].append(row)
        by_category[row["category"]].append(row)

    def aggregate(rows: list[dict]) -> dict:
        completed = [x for x in rows if x.get("status") in {"completed", "incomplete_response"}]
        tool_rows = [x for x in rows if x.get("category") in TOOL_CATEGORIES]
        tool_completed = [x for x in tool_rows if x.get("status") in {"completed", "incomplete_response"}]
        successes = sum(x.get("task_success") is True for x in completed)
        def mean(field: str):
            values = [float(x[field]) for x in rows if x.get(field) is not None]
            return round(statistics.mean(values), 4) if values else None
        return {
            "scheduled_attempts": len(rows),
            "recorded_slots": len(rows),
            "completed_inference_attempts": len(completed),
            "incomplete_responses": sum(x.get("status") == "incomplete_response" for x in completed),
            "request_errors_unknown": len(rows) - len(completed),
            "task_successes": successes,
            "task_success_rate_among_completed": successes / len(completed) if completed else None,
            "grounded_tool_paths_exact": sum(x.get("tool_path_exact") is True for x in completed),
            "tool_paths_completed": sum(x.get("tool_path_completed") is True for x in completed),
            "unexpected_tool_calls": sum(int(x.get("unexpected_tool_call_count") or 0) for x in completed),
            "tool_error_responses": sum(int(x.get("tool_error_response_count") or 0) for x in completed),
            "exact_paths_with_tool_errors": sum(x.get("tool_path_exact") is True and int(x.get("tool_error_response_count") or 0) > 0 for x in completed),
            "recovered_after_tool_error": sum(x.get("recovered_after_tool_error") is True for x in completed),
            "final_json_valid": sum(x.get("final_json_valid") is True for x in completed),
            "final_fields_match": sum(x.get("final_fields_match") is True for x in completed),
            "final_fields_match_ignoring_fence": sum(x.get("final_fields_match_ignoring_fence") is True for x in completed),
            "markdown_fenced_final_responses": sum(x.get("final_markdown_fenced") is True for x in completed),
            "tool_enabled_attempts": len(tool_rows),
            "tool_enabled_completed_responses": len(tool_completed),
            "tool_enabled_request_errors": len(tool_rows) - len(tool_completed),
            "tool_enabled_exact_paths": sum(x.get("tool_path_exact") is True for x in tool_completed),
            "tool_enabled_paths_completed": sum(x.get("tool_path_completed") is True for x in tool_completed),
            "tool_enabled_unexpected_calls": sum(int(x.get("unexpected_tool_call_count") or 0) for x in tool_completed),
            "tool_enabled_error_responses": sum(int(x.get("tool_error_response_count") or 0) for x in tool_completed),
            "tool_enabled_recoveries": sum(x.get("recovered_after_tool_error") is True for x in tool_completed),
            "mean_attempt_wall_seconds": mean("attempt_wall_seconds"),
            "mean_model_request_wall_seconds": mean("model_request_wall_seconds"),
            "mean_model_load_seconds": mean("model_load_seconds"),
            "mean_prompt_tokens": mean("prompt_tokens"),
            "mean_output_tokens": mean("output_tokens"),
            "mean_tokens_per_second": mean("tokens_per_second"),
        }

    summary = {
        "schema_version": SCHEMA_VERSION,
        "campaign_id": config["campaign_id"],
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "configuration": config,
        "attempt_count": len(attempts),
        "recorded_slot_count": len(latest),
        "retry_attempt_count": len(attempts) - len(latest_by_slot),
        "aggregate_basis": "latest completed attempt per slot",
        "task_success_count": sum(x.get("task_success") is True for x in latest),
        "request_error_count": sum(x.get("status") == "request_error" for x in latest),
        "tool_enabled_attempts": sum(x.get("category") in TOOL_CATEGORIES for x in latest),
        "tool_enabled_completed_responses": sum(x.get("category") in TOOL_CATEGORIES and x.get("status") in {"completed", "incomplete_response"} for x in latest),
        "tool_enabled_request_errors": sum(x.get("category") in TOOL_CATEGORIES and x.get("status") == "request_error" for x in latest),
        "tool_enabled_exact_paths": sum(x.get("category") in TOOL_CATEGORIES and x.get("status") in {"completed", "incomplete_response"} and x.get("tool_path_exact") is True for x in latest),
        "tool_enabled_paths_completed": sum(x.get("category") in TOOL_CATEGORIES and x.get("status") in {"completed", "incomplete_response"} and x.get("tool_path_completed") is True for x in latest),
        "tool_enabled_unexpected_calls": sum(int(x.get("unexpected_tool_call_count") or 0) for x in latest if x.get("category") in TOOL_CATEGORIES),
        "tool_enabled_error_responses": sum(int(x.get("tool_error_response_count") or 0) for x in latest if x.get("category") in TOOL_CATEGORIES),
        "tool_enabled_recoveries": sum(x.get("recovered_after_tool_error") is True for x in latest if x.get("category") in TOOL_CATEGORIES),
        "by_model": {},
        "by_model_and_category": {},
        "by_category": {},
        "attempts": attempts,
    }
    for model, rows in by_model.items():
        summary["by_model"][model] = {
            **aggregate(rows),
            "family": model_meta.get(model, {}).get("family"),
            "provider": model_meta.get(model, {}).get("provider"),
            "parameters_billions": model_meta.get(model, {}).get("parameters_billions"),
            "quantization": model_meta.get(model, {}).get("quantization"),
            "screen_vram_budget_gib": model_meta.get(model, {}).get("screen_vram_budget_gib"),
            "model_digests_seen": sorted({x.get("model_digest") for x in rows if x.get("model_digest")}),
        }
    for (model, category), rows in grouped.items():
        summary["by_model_and_category"].setdefault(model, {})[category] = aggregate(rows)
    for category, rows in by_category.items():
        summary["by_category"][category] = aggregate(rows)
    return summary


def _write_outputs(root: Path, events: list[dict], config: dict, registry: dict) -> None:
    attempts = [x for x in events if x.get("event") == "attempt_finished"]
    summary = _summary(events, config, registry)
    temp = root / "summary.json.tmp"
    temp.write_text(json.dumps(summary, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(temp, 0o600)
    temp.replace(root / "summary.json")
    fields = ["model", "model_digest", "task_id", "category", "repeat", "seed", "status", "task_success", "tool_path_exact", "tool_path_completed", "unexpected_tool_call_count", "tool_error_response_count", "recovered_after_tool_error", "final_json_valid", "final_fields_match", "final_fields_match_ignoring_fence", "final_markdown_fenced", "prompt_tokens", "output_tokens", "tokens_per_second", "model_request_wall_seconds", "model_load_seconds", "attempt_wall_seconds", "request_error", "termination_reason"]
    with (root / "attempts.csv.tmp").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(attempts)
    os.chmod(root / "attempts.csv.tmp", 0o600)
    (root / "attempts.csv.tmp").replace(root / "attempts.csv")
    lines = [
        f"# {config['campaign_id']}",
        "",
        f"Slots with recorded results: {summary['recorded_slot_count']} / {config['scheduled_attempts']}",
        f"Finished attempts including retries: {len(attempts)}",
        f"Task successes: {summary['task_success_count']}",
        f"Incomplete model responses: {sum(row.get('incomplete_responses', 0) for row in summary['by_model'].values())}",
        f"Request errors (unknown outcomes): {summary['request_error_count']}",
        "",
        "This fixed microcalibration uses exact tool-call and final-JSON checks. It is exploratory and does not replace KubeLLM Ground Truth.",
        "",
        "| Model | Parameter count | Quantization | Attempts | Successes | Rate among completed | Mean wall seconds | Mean output tokens/s |",
        "|---|---:|---|---:|---:|---:|---:|---:|",
    ]
    for model, row in sorted(summary["by_model"].items()):
        rate = row["task_success_rate_among_completed"]
        rate_text = f"{rate:.3f}" if rate is not None else "—"
        lines.append(
            f"| {model} | {row.get('parameters_billions') or 'undisclosed'} | {row.get('quantization') or 'hosted'} | "
            f"{row['scheduled_attempts']} | {row['task_successes']} | {rate_text} | "
            f"{row['mean_attempt_wall_seconds'] or '—'} | {row['mean_tokens_per_second'] or '—'} |"
        )
    lines.extend(["", "## By capability", "", "| Category | Attempts | Successes | Rate among completed |", "|---|---:|---:|---:|"])
    for category, row in sorted(summary["by_category"].items()):
        rate = row["task_success_rate_among_completed"]
        rate_text = f"{rate:.3f}" if rate is not None else "—"
        lines.append(f"| {category} | {row['scheduled_attempts']} | {row['task_successes']} | {rate_text} |")
    (root / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(root / "summary.md", 0o600)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=REGISTRY_DEFAULT)
    parser.add_argument("--suite", type=Path, default=SUITE_DEFAULT)
    parser.add_argument("--models", help="comma-separated local model tags; defaults to registry-enabled Ollama models")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11437")
    parser.add_argument("--output", type=Path, default=LOCAL_ROOT / "oss-calibration-wave-2026-11-28")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--context-tokens", type=int, default=8192)
    parser.add_argument("--max-output-tokens", type=int, default=2048)
    parser.add_argument("--seed", type=int, default=20261128)
    parser.add_argument("--timeout", type=float, default=240)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--retry-interrupted", action="store_true", help="explicitly retry slots left at attempt_started after process interruption")
    parser.add_argument("--retry-failed-requests", action="store_true", help="explicitly retry completed slots whose inference request failed")
    return parser.parse_args()


@contextmanager
def _exclusive_calibration_lock(output: Path):
    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = output.parent / f".{output.name}.lock"
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(descriptor, "r+") as stream:
        os.fchmod(stream.fileno(), 0o600)
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SystemExit(f"Another calibration process holds the run lock: {lock_path}") from exc
        yield


def _validate_ollama_url(value: str) -> str:
    try:
        parsed = urlparse(value)
        valid = (
            parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost")
            and parsed.port == 11437 and parsed.path in ("", "/")
            and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
        )
    except ValueError:
        valid = False
    if not valid:
        raise SystemExit("Calibration requires the owner-scoped Ollama endpoint on loopback port 11437.")
    return value.rstrip("/")


def main() -> int:
    os.umask(0o077)
    args = _parse_args()
    host = _validate_ollama_url(args.ollama_url)
    if args.repeats < 1 or args.context_tokens < 1 or args.max_output_tokens < 1:
        raise SystemExit("repeats, context tokens, and output tokens must be positive")
    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    suite = json.loads(args.suite.read_text(encoding="utf-8"))
    suite_tasks = suite.get("tasks", [])
    if not suite_tasks:
        raise SystemExit("Calibration suite has no tasks")
    model_meta = {x["id"]: x for x in registry.get("models", [])}
    default_models = [x["id"] for x in registry["models"] if x.get("provider") == "ollama" and x.get("calibration_enabled")]
    models = [x.strip() for x in args.models.split(",") if x.strip()] if args.models else default_models
    if not models or len(models) != len(set(models)):
        raise SystemExit("Choose at least one unique local model tag")
    unknown = sorted(set(models) - set(model_meta))
    if unknown:
        raise SystemExit("Models missing from registry: " + ", ".join(unknown))
    if any(model_meta[x].get("provider") != "ollama" for x in models):
        raise SystemExit("This calibration runner accepts local Ollama models only")

    version = _json_request(f"{host}/api/version", timeout=10).get("version")
    tags_payload = _json_request(f"{host}/api/tags", timeout=30)
    tags = {str(x.get("name")): x for x in tags_payload.get("models", [])}
    model_digests = {}
    for model in models:
        actual, matches = _model_digest(tags, model, model_meta[model].get("ollama_tag_digest"))
        if actual is None:
            raise SystemExit(f"Model tag is not present on the selected private Ollama service: {model}")
        if not matches:
            raise SystemExit(f"Registry digest for {model} does not match the installed Ollama tag; review the registry before running")
        model_digests[model] = actual

    output = args.output if args.output.is_absolute() else ROOT / args.output
    output = output.resolve()
    if not output.is_relative_to(LOCAL_ROOT.resolve()):
        raise SystemExit("Raw calibration output must remain under this worktree's ignored .local/model_calibration directory")
    models_order = list(models)
    random.Random(args.seed).shuffle(models_order)
    task_order = list(suite_tasks)
    slots = []
    for model in models_order:
        for task in task_order:
            for repeat in range(1, args.repeats + 1):
                slot_id = f"{model}::{task['id']}::repeat_{repeat:02d}"
                slots.append({"slot_id": slot_id, "model": model, "task": task, "repeat": repeat})
    config = {
        "schema_version": SCHEMA_VERSION,
        "campaign_id": output.name,
        "models": models,
        "model_digests": model_digests,
        "suite_path": str(args.suite.resolve()),
        "suite_sha256": _sha256(args.suite),
        "registry_path": str(args.registry.resolve()),
        "registry_sha256": _sha256(args.registry),
        "ollama_url": host,
        "ollama_version": version,
        "repeats_per_model_task": args.repeats,
        "task_count": len(suite_tasks),
        "scheduled_attempts": len(slots),
        "context_tokens": args.context_tokens,
        "max_output_tokens": args.max_output_tokens,
        "max_tool_turns": MAX_TOOL_TURNS,
        "temperature": "Ollama model default; omitted from request to match the runner's default behavior",
        "seed": args.seed,
        "tool_sandbox": "predefined deterministic tool responses; no cluster commands executed",
    }
    if args.dry_run:
        print(json.dumps({"campaign": config, "model_order": models_order, "tasks": [x["id"] for x in task_order]}, indent=2))
        return 0

    with _exclusive_calibration_lock(output):
        events_path = output / "events.jsonl"
        manifest_path = output / "campaign.json"
        if output.exists():
            if not args.resume:
                raise SystemExit(f"Output already exists; use --resume only with the exact configuration: {output}")
            if not manifest_path.is_file() or json.loads(manifest_path.read_text(encoding="utf-8")) != config:
                raise SystemExit("Existing calibration manifest differs from this schedule; create a new campaign output directory")
        else:
            if args.resume:
                raise SystemExit("--resume requires an existing campaign directory")
            output.mkdir(parents=True, mode=0o700)
            manifest_path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.chmod(manifest_path, 0o600)
        events = _read_events(events_path)
        states, retry_indices = _event_states(events)
        interrupted = [slot for slot, state in states.items() if state["state"] == "started"]
        if interrupted and not args.retry_interrupted:
            raise SystemExit("Interrupted attempts need inspection; rerun with --resume --retry-interrupted for these slots: " + ", ".join(interrupted))
        for index, slot in enumerate(slots, start=1):
            slot_id = slot["slot_id"]
            state = states.get(slot_id)
            if state and state["state"] == "finished":
                if state.get("status") != "request_error" or not args.retry_failed_requests:
                    continue
            retry_index = retry_indices.get(slot_id, -1) + 1
            if state and state["state"] == "started" and not args.retry_interrupted:
                continue
            start_event = {
                "event": "attempt_started", "slot_id": slot_id, "retry_index": retry_index,
                "model": slot["model"], "task_id": slot["task"]["id"], "repeat": slot["repeat"],
                "started_at_utc": datetime.now(timezone.utc).isoformat(),
            }
            _append_event(events_path, start_event)
            print(f"[{index}/{len(slots)}] {slot['model']} {slot['task']['id']} repeat={slot['repeat']} retry={retry_index}", flush=True)
            attempt_seed = args.seed + slot["repeat"] * 1009 + sum(ord(ch) for ch in slot["task"]["id"])
            result = _run_slot(
                model=slot["model"], model_digest=model_digests[slot["model"]], task=slot["task"], suite=suite,
                host=host, context_tokens=args.context_tokens, max_output_tokens=args.max_output_tokens,
                seed=attempt_seed, timeout=args.timeout, slot_id=slot_id, repeat=slot["repeat"], retry_index=retry_index,
            )
            _append_event(events_path, result)
            events.append(start_event)
            events.append(result)
            states[slot_id] = {"state": "finished", "retry_index": retry_index, "status": result["status"]}
            retry_indices[slot_id] = retry_index
            _write_outputs(output, events, config, registry)
            print(f"  status={result['status']} success={result['task_success']} tool_path={result['tool_path_exact']} final={result['final_fields_match']}", flush=True)
            if result.get("request_error") and "endpoint unavailable" in result["request_error"]:
                print("Stopping after a local endpoint health failure; preserve the ledger and recover the service before resuming.", file=sys.stderr, flush=True)
                break

        _write_outputs(output, events, config, registry)
        summary = _summary(events, config, registry)
        print(json.dumps({"output": str(output), "attempt_count": summary["attempt_count"], "scheduled_attempts": config["scheduled_attempts"], "task_success_count": summary["task_success_count"], "request_error_count": summary["request_error_count"]}, indent=2))
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Interrupted; completed attempt events remain durable in events.jsonl. Resume with the same manifest after review.", file=sys.stderr)
        raise SystemExit(130)
