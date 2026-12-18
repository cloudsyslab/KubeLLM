---
name: kubellm-lab-workflow
description: Develop KubeLLM locally and run validation and lab operations on the Linux lab.
---

# KubeLLM lab workflow

The workstation is the development workspace. Run tests, builds, validation, and lab operations on the lab. Keep local work, credentials, profiles, ignored data, and other worktrees intact.

## Connect on demand

Before lab work, verify GlobalProtect is connected. The bridge recognizes a connected macOS network service explicitly named GlobalProtect when macOS exposes one. When the installed app does not expose that status, inspect the GlobalProtect app, connect it, and complete authentication or MFA as required. Do not infer GlobalProtect status from Tailscale, an SSH result, or a running process. After checking that GlobalProtect says Connected, check the lab with:

```sh
python3 scripts/lab_development.py --globalprotect-confirmed check
```

This is a read-only batch SSH check using the configured lab identity. Successful connections are reused for up to ten idle minutes. Lab jobs persist independently after the connection closes. If VPN, authentication, or SSH fails, report the precise failure and keep independent local work available. Never substitute local validation without the user's instruction.

## Validate local changes

Use the following after confirming GlobalProtect is connected. The command starts one detached job on the lab and prints its job ID before transferring the snapshot.

```sh
python3 scripts/lab_development.py --globalprotect-confirmed run 'python3 -m pytest tests/ -q'
python3 scripts/lab_development.py --globalprotect-confirmed status JOB_ID
```

Each invocation creates a private isolated source snapshot and output log on the lab. It includes tracked source, including uncommitted changes and deletions. Specify `--include path` for each non-ignored untracked source file needed by the job and `--exclude-untracked path` for each intentionally omitted untracked file. The bridge stops and lists any unaccounted-for untracked files instead of producing an incomplete snapshot. Ignored files and paths matching the bridge exclusion rules are excluded. The rules cannot detect every credential or private value, so review the changed and selected paths before transfer. The command refuses an excluded changed path rather than silently omitting it. Benchmark data is omitted by default. Pass `--with-data` only when the check requires it. The lab streams the tracked data from the local HEAD merge base with `origin/main`, and no benchmark data crosses the VPN. The lab must already have the local HEAD merge base with `origin/main`, and committed benchmark data must match that base. Changed data is rejected. `--without-data` also explicitly selects the default. The bridge checks space before staging and keeps at least 1 GiB free at that point. Other concurrent jobs can still consume disk. It never copies a workstation `.venv`, node modules, or private lane configuration. Supply the appropriate lab dependencies in the requested command. The default snapshot is not a Git checkout. For exact committed-candidate validation, add `--committed` to create a detached private lab Git clone and verify its commit ID. This checkout omits `data/` unless `--with-data` is passed. The bridge audits and transfers an incremental Git bundle after the merge base with `origin/main`, then verifies the exact commit in a private shared clone on the lab. The lab canonical object database must contain that base. Changed benchmark data stops the transfer by default. For an explicitly reviewed sanitized archive, `--committed --allow-sanitized-data` allows JSON, Markdown, and CSV benchmark files after the same audit. Non-source paths, binary or oversized blobs, and obvious credentials stop the transfer. Automated scanning is incomplete, so review all commits before transferring. This mode ignores uncommitted changes.

Jobs continue if the SSH connection drops. Reconnect GlobalProtect and query the printed ID; never automatically restart a job after an uncertain transfer or connection failure. A job's log is capped at 64 MiB and can be cut short to preserve the 1 GiB disk reserve. Status reports when output is truncated. The command itself can still write files, so check its resource use. A job's log, manifest, and status stay in the lab owner's `~/.local/state/kubellm-development/jobs/` directory. The isolated workspace is removed after the job ends, including when the command fails. Use `--keep-workspace` to retain generated artifacts intentionally, and run `python3 scripts/lab_development.py --globalprotect-confirmed clean JOB_ID` when they are no longer needed. Cleanup accepts only jobs with recorded completion or setup failure; jobs with uncertain status are preserved. Failed setup removes partial transfers and records a failure. Treat logs as private. Do not put secrets in command arguments.

## Lab boundaries

Inspect only the services, processes, logs, and artifacts relevant to the task. Check ownership before acting on a service. For Kubernetes or benchmark work, follow `$kubellm-benchmarks` and select the private lane explicitly. Never infer a lane from the active Kubernetes context or modify another researcher's resources. Do not start a benchmark through this bridge without the runner's required preflight, configured lane, and teardown.

For merge validation, use `run --committed` with the exact candidate checked out locally, or create an isolated lab checkout for that commit. Preserve the lab canonical checkout, other researchers' worktrees, and their services. Preserve authorship and review transfer contents for credentials and raw evidence before publishing.
