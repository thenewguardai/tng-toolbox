---
description: Delegate investigation, an explicit fix request, or follow-up rescue work to the Copilot rescue subagent
argument-hint: '[--background|--wait] [--read-only] [--model <m>] [--effort low|medium|high] [--continue|--resume[=ID]] [-n NAME] [--allow-tool PATTERN] [--deny-tool PATTERN] [--add-dir PATH] [what Copilot should investigate, solve, or implement]'
allowed-tools: Bash(bash:*), AskUserQuestion, Agent
---

Invoke the `copilot:copilot-rescue` subagent via the `Agent` tool (`subagent_type: "copilot:copilot-rescue"`), forwarding the raw user request as the prompt.

`copilot:copilot-rescue` is a subagent, not a skill — do not call `Skill(copilot:copilot-rescue)` (no such skill) or `Skill(copilot:rescue)` (that re-enters this command and hangs the session). The command runs inline so the `Agent` tool stays in scope.

The final user-visible response must be Copilot's output verbatim, subject to the `copilot-result-handling` skill's safety rules (notably: **STOP after presenting review-like findings; ask before applying any suggested fix**).

Raw user request:
$ARGUMENTS

Execution mode:
- If the request includes `--background`, run the `copilot:copilot-rescue` subagent in the background (Claude can keep working while the dispatch returns the JOB_ID).
- If the request includes `--wait`, run the subagent in the foreground (Copilot's output streams back in this turn).
- If neither flag is present, default to **foreground** for a small, clearly bounded request, and **background** for anything open-ended, multi-step, or likely to run for minutes.
- `--background` and `--wait` are execution flags for Claude Code. Do not strip them yourself — the companion script honors them.

Flags the companion forwards to Copilot CLI (preserve them in the forwarded request; do not treat as natural-language task text):

- **`--read-only`** — suppresses `--allow-all-tools`. Use when the user only wants research/diagnosis/explanation.
- **`--model <name>`** — explicit model override. Pass through verbatim.
- **`--effort low|medium|high`** — reasoning-effort / cost knob (alias `--reasoning-effort`).
- **`--add-dir <path>`** — extra allowed directories (repeatable).
- **`--allow-tool <pattern>`** / **`--deny-tool <pattern>`** — fine-grained tool permissions; patterns like `shell(git:*)`, `read(.env)`, `write(src/*.ts)`, `url(github.com)`, `ServerName(tool)` (repeatable).
- **`--available-tools <list>`** / **`--excluded-tools <list>`** — restrict the entire tool palette (repeatable).
- **`--share-gist`** — publish the session transcript as a secret GitHub gist instead of the local share file.
- **`--continue`** — resume the most recent Copilot session in this directory.
- **`--resume[=ID|name|prefix]`** — resume a specific Copilot session.
- **`-n NAME`** / **`--name NAME`** — name a new session so it can be resumed later.

Operating rules:
- The subagent is a thin forwarder. It uses one `Bash` call to invoke `bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" rescue ...` and returns that stdout as-is.
- Return the Copilot companion stdout verbatim to the user.
- Do not paraphrase, summarize, rewrite, or add commentary before or after it.
- Do not ask the subagent to inspect files, monitor progress, poll `/copilot:status`, fetch `/copilot:result`, call `/copilot:cancel`, summarize output, or do follow-up work of its own.
- Leave the model unset unless the user explicitly asks for one.
- Default to a write-capable Copilot run unless the user explicitly asks for read-only behavior — in which case add `--read-only` to the forwarded request.
- If the helper reports that Copilot is missing or unauthenticated, stop and tell the user to run `/copilot:setup`.
- If the user did not supply a task, ask what Copilot should investigate or implement before invoking the subagent.

Note on session resume: `--continue` / `--resume` / `--name` are documented as global Copilot CLI flags. Official programmatic-mode (`-p`) examples don't demonstrate them, so they may not be honored by every Copilot CLI version when used with `-p`. The companion forwards them; if Copilot ignores them, the rescue starts a fresh session instead. Don't promise the user the resume worked — let the result speak.
