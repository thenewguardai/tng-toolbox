# copilot

**Delegate work to GitHub Copilot CLI from inside Claude Code.**

A second pair of eyes (and hands) you can summon without leaving your session. Surface and naming intentionally mirror [openai/codex-plugin-cc](https://github.com/openai/codex-plugin-cc) so muscle memory carries between the two.

## What you get

| Command | Default mode | What it does |
|---|---|---|
| `/copilot:setup` | sync | Verify Copilot CLI install + auth |
| `/copilot:review` | asks | Code review of branch diff (read-only) |
| `/copilot:adversarial-review` | asks | Design-challenging review (read-only) |
| `/copilot:plan` | asks → wait | Implementation plan, no code changes (read-only) |
| `/copilot:rescue` | asks | Hand a task to Copilot — sync (`--wait`) or async (default) |
| `/copilot:status` | sync | State of a backgrounded job |
| `/copilot:result` | sync | Transcript / log of a backgrounded job |
| `/copilot:cancel` | sync | Stop a running job (kills the process group) |

Every command accepts `--wait` and `--background`. When neither is given, the command estimates work size (where applicable) and asks via `AskUserQuestion`.

Plus:

- **`copilot-rescue` subagent** — invoked by `/copilot:rescue`. Thin forwarder; the slash command and subagent are layered exactly like codex's.
- **`copilot-delegate` skill** — auto-routes natural-language phrases like *"ask Copilot to fix the failing tests"* to `/copilot:rescue`.
- **`copilot-cli-runtime` skill** *(internal, `user-invocable: false`)* — Bash contract for the rescue subagent.
- **`copilot-result-handling` skill** *(internal)* — encodes the result-presentation rules, including: **CRITICAL — never auto-apply review fixes; ask first.**
- **Optional Stop-hook review gate** (`COPILOT_STOP_REVIEW=true`) — runs a Copilot review of the previous Claude turn before stopping; first line is `ALLOW:` or `BLOCK:`.
- **SessionEnd cleanup hook** — removes finished job dirs older than `COPILOT_JOB_RETENTION_DAYS` (default 14).

## Install

```
/plugin marketplace add thenewguardai/tng-toolbox
/plugin install copilot@tng-toolbox
```

Or locally:

```bash
claude --plugin-dir ./copilot-plugin-cc
```

## Requirements

- **GitHub Copilot subscription** (Free, Pro, Pro+, Business, or Enterprise)
- **Copilot CLI** — `npm install -g @github/copilot` or `brew install github/copilot-cli/copilot`
- **Node.js >= 22** (Copilot CLI requirement)
- A **GitHub token** in env: `COPILOT_GITHUB_TOKEN`, `GH_TOKEN`, or `GITHUB_TOKEN` (in that precedence order)
  - **Fine-grained PATs** (`github_pat_...`) with the *Copilot Requests* permission, or **OAuth tokens** (e.g. `gh auth token`)
  - **Classic PATs** (`ghp_...`) are *not supported* by Copilot CLI
- `jq`, `find`, `date` on PATH

Run `/copilot:setup` to verify.

## Usage

### `/copilot:review`

Review the current branch's diff. Read-only — Copilot can't modify files.

```
/copilot:review
/copilot:review --base main
/copilot:review --background --base main focus on auth and data validation
/copilot:review --wait --model gpt-5.2 quick scan of the new helper
```

When neither `--wait` nor `--background` is given, the command runs `git status` and `git diff --shortstat` to gauge size, then recommends one mode and asks via `AskUserQuestion`.

### `/copilot:adversarial-review`

Same machinery as `/copilot:review`, but the prompt asks Copilot to *challenge* the approach: assumptions, alternatives, real-world failure modes, rollback story.

```
/copilot:adversarial-review --background concurrency story
```

### `/copilot:plan`

Get a structured implementation plan. No code is written.

```
/copilot:plan add rate limiting to the public API endpoints
/copilot:plan --wait --model claude-sonnet-4.5 redesign the cache layer
```

### `/copilot:rescue`

Delegate a task. Default mode is **background** (returns a JOB_ID); `--wait` runs synchronously and streams output.

The companion forwards a wide set of Copilot CLI flags. Highlights:

- `--effort low|medium|high` — reasoning-effort / cost knob
- `--continue` / `--resume[=ID|name|prefix]` / `-n NAME` — session continuity (see caveat below)
- `--allow-tool 'shell(git:*)'` / `--deny-tool 'shell(git push)'` — fine-grained tool permissions; patterns include `read(.env)`, `write(src/*.ts)`, `url(github.com)`, `ServerName(tool)`. Repeatable.
- `--available-tools T1,T2` / `--excluded-tools T1,T2` — restrict the entire tool palette
- `--share-gist` — publish the session as a secret GitHub gist (companion suppresses its default `--share=<path>` when this is set)
- `--add-dir <path>` — extra directories Copilot is allowed to read

```
/copilot:rescue fix the failing unit tests
/copilot:rescue --wait fix the small typo in the README
/copilot:rescue --read-only investigate why the integration tests are flaky
/copilot:rescue --model gpt-5.2 --effort high implement a Prometheus exporter for the queue
/copilot:rescue --add-dir ../shared-lib refactor the auth helper
/copilot:rescue --continue keep going on the auth refactor
/copilot:rescue --resume=auth-fix --wait apply the top suggestion from the named session
/copilot:rescue --allow-tool='shell(git:*)' --deny-tool='shell(git push)' rebase onto main
```

Or naturally — the `copilot-delegate` skill catches it:

> "Ask Copilot to figure out why the API gateway times out on cold starts."

### `/copilot:status` / `/copilot:result` / `/copilot:cancel`

```
/copilot:status                                 # most recent job
/copilot:status copilot-20260430T143022Z-12345  # specific job
/copilot:result                                 # transcript of latest
/copilot:cancel                                 # stop the running one
```

To list every job:

```bash
bash $CLAUDE_PLUGIN_ROOT/scripts/copilot-companion.sh list
```

## How it works

The plugin shells out to the `copilot` binary in **programmatic mode** (`copilot -p "<prompt>" --no-ask-user`).

- **Auth** comes from `COPILOT_GITHUB_TOKEN` / `GH_TOKEN` / `GITHUB_TOKEN` (Copilot CLI's own precedence).
- **Single dispatcher** (`scripts/copilot-companion.sh`) handles every subcommand; sub-libs live in `scripts/lib/`.
- **Sync** mode runs Copilot in the foreground, streaming output.
- **Background** mode dispatches under `setsid` so the job survives Claude session exit. Job state lives under `${TMPDIR:-/tmp}/copilot-plugin/jobs/<JOB_ID>/`:
  - `pid`, `meta`, `log`, `share.md` (Copilot's own `--share` markdown transcript), `exit_code`
- **Status is derived, not stored.** `status` checks for `exit_code` first (job done), then `kill -0 PID` (running), else `unknown`. No reaper process needed.
- **Cancel** sends SIGTERM to the *whole process group*, then escalates to SIGKILL after 1s.
- **Prompt templates** live in `prompts/` and are loaded with `{{KEY}}` placeholder substitution.

## Configuration

| Env var | Default | Meaning |
|---|---|---|
| `COPILOT_BIN` | (auto-detected) | Path to the `copilot` binary; useful for tests or non-standard installs |
| `COPILOT_MODEL` | (Copilot's default) | Model to pass to `--model` when not specified per-command |
| `COPILOT_PLUGIN_LOGDIR` | `${TMPDIR:-/tmp}/copilot-plugin` | Where job state is stored |
| `COPILOT_STOP_REVIEW` | `false` | Set to `true` to enable the Stop-hook review gate |
| `COPILOT_JOB_RETENTION_DAYS` | `14` | Age threshold for SessionEnd cleanup |

## Session continuity (caveat)

Copilot CLI documents `--continue`, `--resume[=VALUE]`, and `-n NAME` / `--name` as global flags. The plugin forwards them when you pass them to any command. **However**, the official Copilot CLI programmatic-mode (`-p`) examples don't show these flags in use — so we can't promise every Copilot CLI version honors them in `-p` mode. If your Copilot ignores them in programmatic mode, the dispatch silently starts a fresh session instead of resuming.

If session continuity is critical, prefer `--wait` mode (interactive-shaped invocation may have better resume support) and verify by checking `/copilot:result` for the expected continuation context.

See `DESIGN.md` for the full naming and architecture rationale.

## Tests

```bash
# Integration tests with a mock copilot binary (71 cases at v0.3.0)
bash copilot-plugin-cc/tests/test_copilot_jobs.bash
```

The mock at `tests/mocks/copilot` honors `MOCK_DELAY`, `MOCK_EXIT`, `MOCK_OUTPUT`, `MOCK_SHARE_OUTPUT`, and `MOCK_VERSION` — no real Copilot CLI or GitHub auth required.

## License

MIT — [The New Guard AI](https://thenewguard.ai)
