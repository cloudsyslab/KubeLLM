---
name: kubellm-lab-workflow
description: Start KubeLLM work with a read-only SSH check and carry out lab-directed implementation and validation on the Linux lab.
---

# KubeLLM lab workflow

## Check lab context

At the start of hands-on KubeLLM work from a workstation, connect to the lab over SSH and inspect the hostname, OS, canonical checkout branch and commit, Git status, and registered worktrees. Read `HOST` and `SSH_KEY` in `scripts/lab_ops_native.py` for the configured endpoint and identity. Use batch mode and keep the initial check read-only. For conceptual discussion that does not depend on the lab, work from the available context.

Compare the lab checkout with the active workline before diagnosing code or runtime differences. If the lab is unavailable, report the connection failure and continue independent read-only work where possible.

## Work on the lab

For work assigned to the lab, use its existing feature worktree or create a separate linked feature worktree under `/home/minh/KubeLLM/.local/operator_ui/worktrees/` as the relevant workflow directs. Preserve the canonical checkout, other worktrees, and their services. Run implementation, tests, and diagnostics on the lab. Record relevant state before changing files, and keep credentials, temporary reports, and raw run data in owner-only scratch space outside Git.

Inspect only the services, processes, logs, and artifacts relevant to the task. Check ownership before acting on a service. For Kubernetes or benchmark work, follow `$kubellm-benchmarks` and select the private lane explicitly. Never infer a lane from the active Kubernetes context or modify another researcher's resources.

## Validate and publish

Run the checks required by the repository and the selected workflow in the lab worktree. Record unavailable checks and preserve their output. Make commits and push feature branches from the lab when authorized. A workstation may be used to access GitHub when the lab lacks the required client or authentication.

When transferring existing work from a workstation, preserve its authorship and verify the commit and transfer checksum. Review the file list for credentials, local configuration, generated artifacts, and raw benchmark data. Keep transfer files in owner-only scratch space and preserve uncommitted work in its source checkout.
