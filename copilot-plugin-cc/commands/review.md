---
description: Run a Copilot CLI code review on the current branch's changes
argument-hint: '[--wait|--background] [--base <ref>] [--model <m>] [--effort low|medium|high] [--continue|--resume[=ID]] [-n NAME] [--allow-tool PATTERN] [--add-dir PATH] [focus ...]'
disable-model-invocation: true
allowed-tools: Read, Glob, Grep, Bash(bash:*), Bash(git:*), AskUserQuestion
---

Run a Copilot review of the current branch's uncommitted and committed changes. **Read-only** — Copilot will not modify any files.

Raw slash-command arguments:
`$ARGUMENTS`

Core constraint:
- This command is review-only. Do not fix issues, apply patches, or suggest you are about to make changes.
- Your only job is to run the review and return Copilot's output verbatim to the user.

Execution mode rules:
- If the raw arguments include `--wait`, do not ask. Run in the foreground.
- If the raw arguments include `--background`, do not ask. Launch the review in a Claude background task.
- Otherwise, **estimate the review size** before asking:
  - Run `git status --short --untracked-files=all` plus `git diff --shortstat --cached` and `git diff --shortstat`.
  - For base-branch review, use `git diff --shortstat <base>...HEAD`.
  - Treat untracked files as reviewable work even when `git diff --shortstat` is empty.
  - Only conclude there is nothing to review when both the working tree status and the explicit branch diff are empty.
  - Recommend `Wait for results` only when the review is clearly tiny (~1–2 files, no directory-sized change).
  - In every other case, including unclear size, recommend `Run in background`.
- Then use `AskUserQuestion` exactly once with two options, putting the recommended one first and suffixing its label with `(Recommended)`:
  - `Wait for results`
  - `Run in background`

Argument handling:
- Preserve the user's arguments exactly. Do not strip `--wait` or `--background` yourself; the companion script tolerates them.
- Do not add review instructions or rewrite the user's intent.
- For tighter or more skeptical framing, the user should use `/copilot:adversarial-review` instead.

Flags forwarded to Copilot CLI (preserve in `$ARGUMENTS`, don't strip):
- `--model <name>`, `--effort low|medium|high`
- `--continue`, `--resume[=ID|name|prefix]`, `-n NAME` / `--name NAME` (session continuity — see note below)
- `--allow-tool <pattern>` / `--deny-tool <pattern>`, `--available-tools` / `--excluded-tools` (repeatable)
- `--add-dir <path>` (repeatable), `--share-gist`

Session-resume note: `--continue` / `--resume` / `--name` are documented as global Copilot CLI flags but the official programmatic-mode (`-p`) examples don't demonstrate them. The companion forwards them; some Copilot CLI versions may ignore them in `-p` mode and start a fresh session instead.

Foreground flow:
```bash
bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" review $ARGUMENTS
```
- Return stdout verbatim. Do not paraphrase, summarize, or add commentary.
- Do not fix any issues mentioned. The `copilot-result-handling` skill's CRITICAL: STOP rule applies.

Background flow:
```typescript
Bash({
  command: `bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" review $ARGUMENTS`,
  description: "Copilot review",
  run_in_background: true
})
```
- Do not call `BashOutput` or wait for completion in this turn.
- Tell the user: "Copilot review started in the background."
