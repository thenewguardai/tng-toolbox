---
name: copilot-setup
description: >
  Helps install, authenticate, and troubleshoot the GitHub Copilot CLI for use
  with the copilot plugin. Use when the user asks about installing Copilot CLI,
  setting up GitHub authentication, why a copilot job failed to start, or how
  to verify their Copilot plugin setup.
---

# Copilot CLI Setup & Troubleshooting

The `copilot` plugin shells out to GitHub Copilot CLI in programmatic mode (`copilot -p ...`). It does not bundle its own auth or model — it relies on whatever Copilot CLI you installed.

## Verify the install

```bash
/copilot:setup
```

That runs `scripts/copilot-companion.sh setup`, which checks:

1. The `copilot` binary is on PATH or installed via npm globally
2. Node.js >= 22
3. A GitHub token is set (one of `COPILOT_GITHUB_TOKEN`, `GH_TOKEN`, `GITHUB_TOKEN`)
4. `jq`, `date`, `find` are available
5. `copilot --version` runs cleanly

## Install Copilot CLI

| Method | Command |
|---|---|
| npm (recommended) | `npm install -g @github/copilot` |
| Homebrew | `brew install github/copilot-cli/copilot` |

The npm package requires Node.js 22+. Older versions fail at runtime, not install time.

After install, you can run `copilot init` inside a repo to scaffold a `.github/copilot-instructions.md` file with project-specific guidance for Copilot.

## Authentication

Copilot CLI reads a GitHub token from environment variables, in this order of precedence (highest first):

1. `COPILOT_GITHUB_TOKEN`
2. `GH_TOKEN`
3. `GITHUB_TOKEN`

**Supported token types:**

- **Fine-grained personal access tokens** (the new format, prefix `github_pat_...`) with the **"Copilot Requests"** permission enabled
- **OAuth tokens** from the Copilot CLI's browser login (`copilot login`) or from the GitHub CLI app

**Not supported:** classic personal access tokens (prefix `ghp_...`). If you create a token at github.com/settings/tokens and it starts with `ghp_`, Copilot CLI will reject it.

The simplest path if you have the GitHub CLI installed and signed in:

```bash
export GH_TOKEN="$(gh auth token)"
```

Note: that's not persistent — add it to your shell profile if you want it on every shell start.

You need an active **GitHub Copilot subscription** (Free, Pro, Pro+, Business, or Enterprise) on the account the token belongs to.

## Custom instructions hierarchy

Copilot CLI reads project- and user-level "custom instructions" files automatically. From highest precedence to lowest:

1. `~/.copilot/copilot-instructions.md` — global, applies to every repo
2. `.github/copilot-instructions.md` — repo-scoped (created by `copilot init`)
3. `.github/instructions/**/*.instructions.md` — repo-scoped, modular (per-area)
4. `AGENTS.md` (at the repo root or current working directory) — agent-style guidance file
5. `Copilot.md`, `GEMINI.md`, `CODEX.md` — repo-scoped overrides

Copilot reads these for *every* invocation, including programmatic (`-p`). If you want different guidance for the rescue use case versus interactive use, scope it via the modular `.github/instructions/` form. Keep instructions concise — long instructions dilute their effect.

If you want to bypass them for a single run (e.g., a quick `--read-only` review unaffected by repo-specific opinions), the companion can pass any extra Copilot CLI flag through; `--no-custom-instructions` disables AGENTS.md loading. Run a one-off via:

```bash
bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" rescue --no-custom-instructions ...
```

## Common failures

**`copilot: command not found`**
The binary isn't on PATH. Either install it (above), or set `COPILOT_BIN=/path/to/copilot` and the plugin scripts will use that.

**`Error: GitHub authentication failed` / token rejected**
- Verify the token isn't a classic `ghp_...` PAT (not supported).
- Run `/copilot:setup` to confirm which env var is set.
- For OAuth via gh CLI: `gh auth status` should show you logged in; `gh auth token` should produce a token.
- For fine-grained PATs: confirm the **"Copilot Requests"** permission is enabled on the token.

**Copilot job started but `status` says `failed (N)` immediately**
Look at the log: `bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" result <JOB_ID>`. The most common causes:

- A missing `--add-dir` for a path Copilot needs to access — Copilot CLI rejects paths outside its allowed list when `--allow-all-paths` isn't set.
- A required tool was denied. The companion passes `--allow-all-tools` by default; if you used `--read-only`, the run is more restricted.
- Tool-pattern syntax error in `--allow-tool` / `--deny-tool`. Patterns are like `shell(git:*)`, `read(.env)`, `write(src/*.ts)`, `url(github.com)`.

**Job stays `running` forever**
Copilot may be blocked on a tool approval. Programmatic mode passes `--no-ask-user`, which should prevent prompts, but if a custom tool ignores that flag it will hang. Cancel and retry with `--allow-all-tools` (already the default for `/copilot:rescue`) or narrow the task scope.

**`unknown` status**
The PID file points at a process that no longer exists, but no exit code was recorded. Usually means the host rebooted while a job was running. Safe to delete the job dir under `${TMPDIR:-/tmp}/copilot-plugin/jobs/`.

## Where job state lives

```
${TMPDIR:-/tmp}/copilot-plugin/jobs/<JOB_ID>/
├── pid           # PID of the supervising shell (process-group leader)
├── meta          # KEY=value: task, model, effort, name, resume, started_at, share_path
├── log           # Combined stdout+stderr
├── share.md      # Copilot's --share transcript (or absent if --share-gist was used)
└── exit_code     # Written when the job exits
```

Override the location with `COPILOT_PLUGIN_LOGDIR=/path/to/dir` in your environment if `/tmp` isn't appropriate (e.g., wiped on reboot and you want jobs to persist).

## Choosing a model

The plugin doesn't hardcode a model list — pass `--model <name>` and Copilot decides whether it's valid. The default is whatever Copilot CLI is currently shipping (this changes; the docs are the source of truth). Use `copilot` interactively and run `/model` to see what your subscription allows.

Common knobs:

- `--model <name>` — pick a specific model
- `--effort low|medium|high` — reasoning-effort knob (cost/quality tradeoff)

Both are passed through verbatim; we don't validate model names or effort levels client-side.

## Session continuity

Copilot CLI maintains sessions across invocations. The plugin exposes:

- `--continue` — resume the most recent session in this directory
- `--resume[=ID|name|prefix]` — resume a specific session
- `-n NAME` / `--name NAME` — name a new session so it can be resumed by name later

The official programmatic-mode (`-p`) examples in GitHub's docs don't show these in use, so we can't promise they always work in programmatic invocations — they're documented as global flags, and the companion passes them through. If your Copilot CLI version ignores them, the rescue will silently start a fresh session instead of resuming.
