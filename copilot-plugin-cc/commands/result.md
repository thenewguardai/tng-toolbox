---
description: Show the transcript or log output of a Copilot job
argument-hint: '[JOB_ID]'
disable-model-invocation: true
allowed-tools: Bash(bash:*)
---

Print the result of a backgrounded Copilot job. If `$ARGUMENTS` is empty, the most recent job is used.

Run:
```bash
bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" result $ARGUMENTS
```

The script prefers Copilot's own `--share` markdown transcript when present, and falls back to the raw log if the job hasn't produced a transcript yet (typically because it's still running or crashed early).

Show the output verbatim. Don't summarize — the whole point is the user wants to see what Copilot produced.

If the job is still running, mention that: the result so far may be partial. The `copilot-result-handling` skill's CRITICAL: STOP rule still applies — do not auto-apply any review-style suggestions in the output without asking first.
