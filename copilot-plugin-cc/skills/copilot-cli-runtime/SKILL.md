---
name: copilot-cli-runtime
description: Internal helper contract for calling the copilot-companion runtime from Claude Code
user-invocable: false
---

# Copilot Runtime

Use this skill only inside the `copilot:copilot-rescue` subagent.

Primary helper:
- `bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" rescue "<raw arguments>"`

Execution rules:
- The rescue subagent is a forwarder, not an orchestrator. Its only job is to invoke `rescue` once and return that stdout unchanged.
- Prefer the helper over hand-rolled `git`, direct `copilot` CLI strings, or any other Bash activity.
- Do not call `setup`, `review`, `adversarial-review`, `plan`, `status`, `result`, `cancel`, or `cleanup` from `copilot:copilot-rescue`.
- Use `rescue` for every rescue request, including diagnosis, planning, research, and explicit fix requests.
- Default to a write-capable Copilot run by NOT adding `--read-only`, unless the user explicitly asks for read-only behavior or only wants review, diagnosis, or research without edits.

Argument handling:

- `--background` / `--wait` are Claude-side execution controls. Pass them through to `rescue` as-is — the companion script honors them.
  - `--wait` → companion runs Copilot synchronously and streams the output back.
  - `--background` (default when neither is present) → companion dispatches under setsid and returns a JOB_ID.
- `--model <name>` — pass through verbatim. Don't normalize model names; Copilot CLI accepts whatever the user's subscription allows.
- `--effort low|medium|high` (alias `--reasoning-effort`) — pass through if the user named a level.
- `--read-only` — pass through. Suppresses `--allow-all-tools` so Copilot can't modify files.
- `--add-dir <path>` — pass through (repeatable). Adds directory to Copilot's allowed-paths list.
- `--allow-tool <pattern>` / `--deny-tool <pattern>` — pass through (repeatable). Patterns Copilot CLI recognizes:
  - `shell(git:*)` — only git commands
  - `shell(git push)` — specific shell command
  - `read`, `read(.env)` — file reads (with optional path pattern)
  - `write`, `write(src/*.ts)` — file writes (with optional path pattern)
  - `url(github.com)`, `url(https://*.api.com)` — URL access
  - `memory` — agent memory storage
  - `ServerName(tool_name)`, `ServerName` — MCP server tools
- `--available-tools T1,T2` / `--excluded-tools T1,T2` — pass through (repeatable). Restrict the entire tool palette.
- `--share-gist` — pass through. Companion suppresses its default `--share=<path>` when `--share-gist` is set.

Session continuity (Copilot CLI session flags):

- `--continue` — resume the most recent Copilot session from the current cwd.
- `--resume[=VALUE]` — resume by session ID, prefix, or name. Bare `--resume` lets Copilot pick.
- `-n NAME` / `--name NAME` — name the new session so it can be resumed later by name.

These are documented as global Copilot CLI flags. The official programmatic-mode (`-p`) examples in [GitHub's docs](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference) don't show them in use with `-p`, so we can't promise they work in every Copilot CLI version. The companion passes them through; if Copilot ignores them in programmatic mode the dispatch still succeeds with a fresh session.

Copilot CLI realities:

- The default model is whatever Copilot is currently shipping. Pass `--model` only when the user named one.
- The `--no-ask-user` flag is added automatically by the companion. If a Copilot tool ignores it and prompts anyway, the job will hang — surface that as a `running` job that the user can `/copilot:cancel`.
- Classic personal access tokens (`ghp_...`) are **not** supported. Auth requires a fine-grained PAT (`github_pat_...`) or an OAuth token (typically via `gh auth token` or the Copilot CLI's browser login).

Safety rules:

- Default to write-capable Copilot work in `copilot:copilot-rescue` unless the user explicitly asks for read-only.
- Do not inspect the repository, read files, grep, monitor progress, poll status, fetch results, cancel jobs, summarize output, or do any follow-up work of your own.
- Return the stdout of the `rescue` command exactly as-is.
- If the Bash call fails or Copilot cannot be invoked, return nothing. Do not improvise.
