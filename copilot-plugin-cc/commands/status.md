---
description: Show the status of a backgrounded Copilot job (running, done, failed)
argument-hint: '[JOB_ID]'
disable-model-invocation: true
allowed-tools: Bash(bash:*)
---

Report the status of a Copilot job. If `$ARGUMENTS` is empty, the most recent job is used.

Run:
```bash
bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" status $ARGUMENTS
```

Show the script's output to the user. The status will be one of:

- `running` — Copilot is still working
- `done` — exited 0
- `failed (N)` — exited with non-zero code N
- `unknown` — pid file gone, no exit code (probably crashed or system reboot)

If they want the actual output, point them at `/copilot:result` (with the same JOB_ID if specified). If `running` and they want to stop it, `/copilot:cancel`.

To see *all* jobs (not just one), run:
```bash
bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" list
```
