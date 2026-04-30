---
description: Cancel a running Copilot job
argument-hint: '[JOB_ID]'
disable-model-invocation: true
allowed-tools: Bash(bash:*)
---

Stop a backgrounded Copilot job. If `$ARGUMENTS` is empty, the most recent running job is targeted.

Run:
```bash
bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" cancel $ARGUMENTS
```

The script sends SIGTERM to the entire process group (so Copilot's tool subprocesses are killed too), waits a second, then escalates to SIGKILL if needed. The job's exit code is recorded as `130` (the conventional "interrupted by signal" code) so subsequent `/copilot:status` calls show `failed (130)`.

If the job had already finished, the script reports that and does nothing.
