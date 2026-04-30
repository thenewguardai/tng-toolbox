---
description: Ask Copilot CLI for an implementation plan without writing any code
argument-hint: '[--wait|--background] [--model <m>] [--effort low|medium|high] [--continue|--resume[=ID]] [-n NAME] <what to plan>'
disable-model-invocation: true
allowed-tools: Bash(bash:*), AskUserQuestion
---

Have Copilot produce a structured implementation plan for the user's request, **without modifying any files**.

Raw slash-command arguments:
`$ARGUMENTS`

Execution mode rules:
- If the raw arguments include `--wait`, run in the foreground.
- If the raw arguments include `--background`, launch in a Claude background task.
- Otherwise, recommend `Wait for results` (planning is fast and the user almost always wants the plan inline). Use `AskUserQuestion` once with two options:
  - `Wait for results (Recommended)`
  - `Run in background`

Foreground flow:
```bash
bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" plan $ARGUMENTS
```
- Show the plan to the user verbatim.

Background flow:
```typescript
Bash({
  command: `bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" plan $ARGUMENTS`,
  description: "Copilot plan",
  run_in_background: true
})
```
- Tell the user: "Copilot plan started in the background. Check the bash output once it completes."

Flags forwarded to Copilot CLI (preserve in `$ARGUMENTS`, don't strip):
- `--model <name>`, `--effort low|medium|high`
- `--continue`, `--resume[=ID|name|prefix]`, `-n NAME` / `--name NAME`
- `--allow-tool` / `--deny-tool` (rarely useful for planning, but pass through if asked)

Notes:
- This command is read-only — Copilot will not write code.
- If the user wants Copilot to *implement* the plan after seeing it, that's a `/copilot:rescue` invocation. Copilot CLI does have session continuity (`--continue` / `--resume`) — if the rescue passes one of those flags, Copilot may pick up where the plan left off; we can't promise it works in programmatic mode for every CLI version.
