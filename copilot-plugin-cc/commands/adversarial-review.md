---
description: Run a Copilot review that challenges the implementation approach and design choices
argument-hint: '[--wait|--background] [--base <ref>] [--model <m>] [--effort low|medium|high] [--continue|--resume[=ID]] [-n NAME] [--allow-tool PATTERN] [--add-dir PATH] [focus ...]'
disable-model-invocation: true
allowed-tools: Read, Glob, Grep, Bash(bash:*), Bash(git:*), AskUserQuestion
---

Run an adversarial Copilot review. Position it as a *challenge* review that questions the chosen implementation, design choices, tradeoffs, and assumptions — not a stricter pass over implementation defects.

Raw slash-command arguments:
`$ARGUMENTS`

Core constraint:
- This command is review-only. Do not fix issues, apply patches, or suggest you are about to make changes.
- Your only job is to run the review and return Copilot's output verbatim to the user.
- Keep the framing focused on whether the current approach is the right one, what assumptions it depends on, and where the design could fail under real-world conditions.

Execution mode rules:
- If the raw arguments include `--wait`, do not ask. Run in the foreground.
- If the raw arguments include `--background`, do not ask. Launch in a Claude background task.
- Otherwise, **estimate the review size** the same way `/copilot:review` does:
  - `git status --short --untracked-files=all`, plus `git diff --shortstat --cached` and `git diff --shortstat` for working-tree review.
  - `git diff --shortstat <base>...HEAD` for branch review.
  - Recommend `Wait for results` only for tiny reviews (~1–2 files); recommend `Run in background` otherwise.
- Then use `AskUserQuestion` exactly once with two options, recommended first, suffixed `(Recommended)`:
  - `Wait for results`
  - `Run in background`

Argument handling:
- Preserve the user's arguments exactly.
- Do not weaken the adversarial framing or rewrite the user's focus text.
- Unlike `/copilot:review`, this command **does** accept extra focus text after the flags. Pass it through.

Flags forwarded to Copilot CLI (preserve in `$ARGUMENTS`, don't strip):
- `--model <name>`, `--effort low|medium|high`
- `--continue`, `--resume[=ID|name|prefix]`, `-n NAME` / `--name NAME`
- `--allow-tool <pattern>` / `--deny-tool <pattern>`, `--available-tools` / `--excluded-tools`
- `--add-dir <path>`, `--share-gist`

Session-resume caveat is the same as `/copilot:review` — the companion forwards `--continue` / `--resume` / `--name` but Copilot CLI may not honor them in `-p` programmatic mode depending on version.

Foreground flow:
```bash
bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" adversarial-review $ARGUMENTS
```
- Return stdout verbatim. The `copilot-result-handling` skill's CRITICAL: STOP rule applies.

Background flow:
```typescript
Bash({
  command: `bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" adversarial-review $ARGUMENTS`,
  description: "Copilot adversarial review",
  run_in_background: true
})
```
- Do not poll output in this turn.
- Tell the user: "Copilot adversarial review started in the background."
