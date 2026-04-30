# copilot — Design Notes

**Status:** Shipped (v0.3.0)
**Plugin type:** Slash commands + subagent + skills + opt-in hooks

This file captures the design decisions for the `copilot` plugin so future edits can be made against an explicit baseline.

## Naming

The plugin's manifest `name` is `copilot` — that's what governs the `/copilot:*` slash-command namespace and the `/plugin install copilot@tng-toolbox` install handle. The directory and marketplace `source` path are `copilot-plugin-cc/` for repo-level discoverability — mirroring the upstream `codex-plugin-cc` convention. Don't conflate the two: changing the manifest `name` would break user-facing slash commands.

## Purpose

Let a Claude Code user delegate work to GitHub Copilot CLI without leaving their session. Two flavors:

- **Read-only consultations** (`/copilot:review`, `/copilot:adversarial-review`, `/copilot:plan`) — Copilot can't modify files. Used as a second pair of eyes.
- **Task delegation** (`/copilot:rescue`) — investigation, fixes, implementation. Default is async (returns a JOB_ID), `--wait` runs synchronously.

The surface intentionally mirrors `codex-plugin-cc`: same command names, same `--wait`/`--background` UX, same subagent forwarder pattern, same internal-skill split. A user familiar with one should be productive on the other immediately.

## Important correctness notes (from upstream verification)

The original brainstorm — and v0.1/v0.2 of this plugin — encoded several assumptions that turned out to be wrong when verified against the [comprehensive command reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference) and [best-practices guide](https://docs.github.com/en/copilot/how-tos/copilot-cli/cli-best-practices):

| Earlier claim | Actual |
|---|---|
| `--continue` / `--resume` don't exist | They **do** exist as global Copilot CLI flags. Plus `-n NAME` / `--name` for naming a session at start. The official `-p` examples don't show them in use, so we forward them but don't promise they work in every Copilot CLI version. |
| `--effort` is Codex-only | Wrong — Copilot CLI has `--effort low\|medium\|high` (alias `--reasoning-effort`). |
| Default model is Sonnet 4.5 | Best-practices page says **Opus 4.5**. The about-page said Sonnet 4.5. Don't hardcode either; the docs are the source of truth and it shifts. |
| `gh copilot` as fallback binary | **Different product** (the older suggest/explain extension). Removed. |
| Token format example used `ghp_...` | Classic PATs are **not supported** by Copilot CLI. Use fine-grained PATs (`github_pat_...`) with the *Copilot Requests* permission, or OAuth via `gh auth token` / browser login. |

What we got right and is still true:

| Claim | Confirmed |
|---|---|
| `--no-ask-user` is required in programmatic mode | Yes — the Copilot CLI prompts otherwise and hangs. |
| Auth precedence `COPILOT_GITHUB_TOKEN` > `GH_TOKEN` > `GITHUB_TOKEN` | Yes. |
| Tool-permission patterns are rich (`shell(git:*)`, `read(.env)`, `write(src/*.ts)`, `url(github.com)`, `ServerName(tool)`) | Yes — and they work programmatically. |
| `--share=<path>` and `--share-gist` work with `-p` | Yes, confirmed in `-p` examples. |
| `-s` / `--silent` strips usage/decoration in `-p` mode | Yes, recommended in `-p` examples. We auto-add it for review-style commands. |

## Architecture

```
copilot-plugin-cc/
├── .claude-plugin/plugin.json     # name: "copilot", version: "0.2.0"
├── agents/
│   └── copilot-rescue.md          # Subagent forwarder for /copilot:rescue
├── commands/
│   ├── setup.md
│   ├── review.md
│   ├── adversarial-review.md
│   ├── plan.md
│   ├── rescue.md                  # → invokes copilot-rescue subagent
│   ├── status.md
│   ├── result.md
│   └── cancel.md
├── hooks/
│   └── hooks.json                 # Stop (opt-in) + SessionEnd (cleanup)
├── prompts/
│   ├── review.md                  # {{BASE}}, {{FOCUS}} placeholders
│   ├── adversarial-review.md
│   ├── plan.md                    # {{REQUEST}}
│   └── stop-review-gate.md        # {{CLAUDE_RESPONSE_BLOCK}}
├── scripts/
│   ├── copilot-companion.sh       # Single dispatcher
│   ├── _run-job.sh                # Async supervisor (process-group leader)
│   ├── stop-review-gate-hook.sh   # Stop hook (gated by COPILOT_STOP_REVIEW)
│   ├── session-cleanup-hook.sh    # SessionEnd hook
│   └── lib/
│       ├── common.sh              # bin discovery, prompt loading, env helpers
│       ├── check.sh               # cmd_setup
│       ├── run.sh                 # cmd_review, cmd_adversarial_review, cmd_plan
│       └── jobs.sh                # cmd_rescue, status/result/cancel/list/cleanup
├── skills/
│   ├── copilot-setup/SKILL.md           # public — install/auth/troubleshooting
│   ├── copilot-delegate/SKILL.md        # public — natural-language → /copilot:rescue
│   ├── copilot-cli-runtime/SKILL.md     # internal — runtime contract for the subagent
│   └── copilot-result-handling/SKILL.md # internal — CRITICAL: STOP rule for review output
└── tests/
    ├── test_copilot_jobs.bash     # 51 cases at v0.2.0
    └── mocks/copilot              # Env-controlled test double
```

## Mode model

Every command takes `--wait` and `--background`. When neither is given, the slash command (in Claude's hands) decides:

| Command | Default when neither flag is given |
|---|---|
| `setup` | Always sync — there's nothing to background |
| `review` / `adversarial-review` | Estimate diff size with `git diff --shortstat`; recommend `Wait` for tiny (~1–2 files) and `Background` otherwise; ask via `AskUserQuestion` |
| `plan` | Recommend `Wait` (planning is fast, output is wanted inline); still asks |
| `rescue` | Subagent decides: small/bounded → `--wait`, open-ended → background |
| `status` / `result` / `cancel` | Always sync |

The companion script tolerates `--wait`/`--background` in its own argv and silently strips them — they're slash-command-level controls, not Copilot CLI flags.

## Job state layout

Each `/copilot:rescue` (default mode) creates a directory under `$COPILOT_PLUGIN_LOGDIR` (default `${TMPDIR:-/tmp}/copilot-plugin/jobs`):

```
jobs/copilot-<utc timestamp>-<pid>/
├── pid          # PID of the _run-job.sh process group leader
├── meta         # KEY=value: task, model, started_at, read_only, share_path
├── log          # Combined stdout+stderr from copilot
├── share.md     # Copilot's --share markdown transcript
└── exit_code    # Written atomically by _run-job.sh when copilot exits
```

**Status is derived, not stored.** `cmd_status` checks:

1. `exit_code` exists → done (`0` = success, anything else = `failed (N)`)
2. `pid` is alive (`kill -0`) → running
3. neither → unknown / lost

This avoids needing a reaper process to update a status field. The supervisor (`_run-job.sh`) writes `exit_code` atomically (write to `.tmp` then `mv`), so there's no half-written state for a concurrent reader.

## Process-group handling

Background dispatch uses `setsid` so the supervised job runs in a fresh process group. Cancel sends SIGTERM to `-$PID` (negative PID = the whole group), which kills Copilot's tool subprocesses too — without this, `cancel` would orphan a build tool, language server, etc. that Copilot launched.

If SIGTERM doesn't take effect within 1s, escalate to SIGKILL on the same group.

## Subagent forwarder pattern

`/copilot:rescue` is a slash command that invokes the `copilot:copilot-rescue` subagent (via `Agent` tool, `subagent_type: "copilot:copilot-rescue"`). The subagent is a **thin Bash forwarder** — its only job is to call `copilot-companion.sh rescue ...` exactly once and return that stdout unchanged.

Why two layers?
- The slash command handles user-facing UX (`AskUserQuestion`, parsing `--wait`/`--background`).
- The subagent isolates Copilot's output from the main Claude context, so a long Copilot transcript doesn't pollute the parent thread.
- The subagent has access to the `copilot-cli-runtime` and `copilot-result-handling` skills, which encode the forwarding rules and the **CRITICAL: STOP** post-review safety policy.

This mirrors codex-plugin-cc's `codex-rescue` pattern exactly. Same surface, same isolation guarantees.

## Hooks

`hooks/hooks.json` registers two hooks:

### Stop — review gate (opt-in)

Gated on `COPILOT_STOP_REVIEW=true`. When enabled, the hook reads the previous assistant turn from the session transcript, asks Copilot to review it via `prompts/stop-review-gate.md`, and:

- If Copilot's response contains `ALLOW: <reason>`, exit 0 (let Claude stop).
- If `BLOCK: <reason>`, emit a Claude Code hook decision JSON (`{"decision": "block", "reason": "..."}`) so Claude is forced to keep working.

The verdict scan is **forgiving**: it finds the first line starting with `ALLOW:` or `BLOCK:`, not necessarily the literal first line. Real Copilot output often has preamble; a strict first-line check would silently fail.

When `COPILOT_STOP_REVIEW` is unset or `false`, the hook exits 0 immediately. No-op for users who haven't opted in.

### SessionEnd — stale-job cleanup

Calls `copilot-companion.sh cleanup`, which removes finished job directories older than `COPILOT_JOB_RETENTION_DAYS` (default 14). Running jobs are skipped — only `done`/`failed`/`unknown` entries past the age cutoff are deleted.

Always exits 0 even if cleanup hits an error — a hiccup must never block session shutdown.

## Skill split

| Skill | `user-invocable` | Purpose |
|---|---|---|
| `copilot-setup` | true (default) | Public — installation/auth/troubleshooting |
| `copilot-delegate` | true | Public — auto-route natural-language delegation to `/copilot:rescue` |
| `copilot-cli-runtime` | **false** | Internal — Bash contract for the rescue subagent only |
| `copilot-result-handling` | **false** | Internal — output-presentation rules + the CRITICAL STOP post-review rule |

Internal skills are never matched by description against user phrasing; they only get loaded by the subagent's `skills:` frontmatter list.

## Forwarded flags

`copilot_parse_common_flags` recognizes and `copilot_append_common_cmd_flags` forwards the following to Copilot CLI:

| Flag (input) | Forwarded as | Repeatable |
|---|---|---|
| `--read-only` | suppresses our default `--allow-all-tools` | no |
| `--model M` / `--model=M` | `--model M` | no |
| `--effort L` / `--effort=L` / `--reasoning-effort=L` | `--effort L` | no |
| `-n N` / `--name N` / `--name=N` | `--name N` | no |
| `--continue` | `--continue` | no |
| `--resume` (bare) | `--resume` | no |
| `--resume=V` | `--resume=V` | no |
| `--add-dir D` | `--add-dir D` | yes |
| `--allow-tool P` / `--allow-tool=P` | `--allow-tool=P` | yes |
| `--deny-tool P` / `--deny-tool=P` | `--deny-tool=P` | yes |
| `--available-tools L` | `--available-tools=L` | yes |
| `--excluded-tools L` | `--excluded-tools=L` | yes |
| `--share-gist` | `--share-gist`, suppresses default `--share=<path>` | no |
| `--base B` (review-style only) | not forwarded; used to scope the diff | no |
| `--wait` / `--background` | silently consumed (Claude-side execution control) | no |

For sync read-only commands (`review`, `adversarial-review`, `plan`), the companion auto-adds `-s` for clean output relay. For `rescue` we do *not* add `-s` — the full transcript is preserved in the job log for diagnostics.

## What's intentionally not built

- **App-server broker** — Copilot CLI has no app-server endpoint to broker (Codex CLI does, hence codex-plugin-cc's TS broker layer).
- **Fleet mode** (`/fleet`) — Copilot's parallel subagent execution; documented but interactive-only.
- **Cloud delegation** (`/delegate`) — sends the task to GitHub's hosted Copilot agent. Different mental model from local rescue; would muddle the surface.
- **Plan mode** (`--mode=plan` / `--plan`) — interactive: pauses for approval before implementing. Doesn't compose with programmatic `-p`. Our `/copilot:plan` is a different concept (read-only structured plan via prompt template).
- **Remote / connect** (`--remote`, `--connect`) — out of scope.
- **Model-specific prompting skill** — Codex bundles `gpt-5-4-prompting`; Copilot is multi-provider so a single model-specific skill is the wrong abstraction.
- **`--output-format=json`** — we relay output verbatim; structured-output parsing isn't needed yet. Can add if a future feature wants it.
