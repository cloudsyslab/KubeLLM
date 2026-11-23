---
name: kubellm-lab-workflow
description: Start hands-on KubeLLM work from a workstation with read-only lab context over SSH, then use the Linux lab for relevant diagnostics and isolated validation.
---

# KubeLLM lab workflow

## Start with the lab context

At the start of hands-on KubeLLM work from a workstation, make a brief read-only SSH connection to the lab. For conceptual discussion that does not depend on current repository or runtime state, stay local.

Read `HOST` and `SSH_KEY` in `scripts/lab_ops_native.py` for the configured lab endpoint and identity. Use them for a batch-mode SSH command that reports the lab hostname and OS, `/home/minh/KubeLLM` branch and commit, its short Git status, and its registered worktrees. Keep the probe read-only. Report an unavailable connection and continue with local evidence where possible.

Compare the lab commit and branch with the active local worktree before diagnosing a code or runtime difference. The lab's canonical checkout describes its current services. Inspect its code and logs when relevant, but make code changes in the local feature worktree.

## Use the lab for diagnostics

Inspect only the lab services, processes, logs, and artifacts that bear on the task. Check ownership before acting on a service. Do not edit or switch branches in `/home/minh/KubeLLM`, replace its code, or restart a service to test a change. Put temporary reports and transferred files in owner-only scratch space outside tracked data.

For Kubernetes or benchmark work, follow `$kubellm-benchmarks` and its selected private-lane rules. Do not infer a lane from the active Kubernetes context or inspect or change another researcher's resources.

## Validate local code on Linux

When Linux validation would answer a question that local tests cannot, create a separate detached worktree from the reviewed base commit under `/home/minh/KubeLLM/.local/operator_ui/worktrees/`. Keep the canonical checkout and its services running as they are.

- If the tested commit is already present on the lab, check out that exact commit in the detached worktree.
- For uncommitted changes or commits unavailable on the lab, prepare a private transfer archive from the reviewed base. Include `git diff --binary <base>` for committed, staged, and unstaged tracked changes, plus a tar archive of required files from `git ls-files --others --exclude-standard`. Inspect the file list and exclude credentials, local configuration, raw benchmark data, and generated artifacts. Record the base commit and SHA-256 of the complete archive. Transfer it to owner-only lab scratch space over SSH, verify its checksum before extraction, apply the patch to the detached worktree, and unpack added files at their repository paths.
- Run the relevant Linux checks inside that worktree. Save logs and reports in owner-only scratch space. Cluster-backed checks still require the benchmark skill's explicit private lane and preflight.
- After validation, inspect the test worktree's status. Remove only the disposable worktree created for this check, and only when it is clean. Preserve the worktree and report its path if useful changes or unexplained files remain.

Keep validation read-only with respect to shared services. If a check requires changing, stopping, or replacing a live service, ask the user before taking that action.
