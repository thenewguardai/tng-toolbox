# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

`tng-toolbox` is a **Claude Code plugin marketplace** — a monorepo of independent plugins. Each top-level plugin directory is self-contained with its own `plugin.json`, hooks, commands, scripts, skills, and tests. `.claude-plugin/marketplace.json` registers the shipping plugins.

Currently shipping:
- **chronicle** — git-notes provenance for AI conversations on commits
- **copilot** — delegate work to GitHub Copilot CLI; review/adversarial-review/plan/rescue with `--wait`/`--background`, session continuity (`--continue`/`--resume`/`--name`), `--effort`, fine-grained tool permissions, rescue subagent, opt-in Stop review gate. Surface mirrors openai/codex-plugin-cc.
- **pii-guard**: PreToolUse hook that refuses tool calls sending the user's personal details (account email, git email, configured values and patterns) to hosts outside a safe list
- **session-recall**: a skill plus a stdlib SQLite full-text index over the Claude Code and Codex transcripts on disk, for recalling what past sessions said, decided or ran

Design-only (no implementation yet): **scope-guard** — see `scope-guard/DESIGN.md` and the queue in `ROADMAP.md`.

## Testing

Each plugin's tests are invoked directly — nothing is wired into an npm/make runner.

### chronicle

```bash
# Python unit tests (unittest, 100+ tests covering format-transcript.py)
python3 -m unittest chronicle/tests/test_format_transcript.py -v

# Run a single Python test class or method
python3 -m unittest chronicle.tests.test_format_transcript.TestRedactSecrets
python3 -m unittest chronicle.tests.test_format_transcript.TestRedactSecrets.test_<name>

# Bash integration tests (spins up temp git repos, exercises chronicle.sh end-to-end)
bash chronicle/tests/test_chronicle_sh.bash
```

Integration tests require `git`, `jq`, and `python3` on PATH.

### pii-guard

```bash
# Python unit tests (unittest; in-process cases plus the hook contract end to end)
python3 -m unittest pii-guard/tests/test_pii_guard.py -v
```

Tests use synthetic values only. Never put a real person's details in a test,
fixture or example: this repo is public.

### session-recall

```bash
# Python unit tests (unittest; parsing, refresh, search and the command line)
python3 -m unittest session-recall/tests/test_session_recall.py -v
```

Fixtures are synthetic. Never copy text from a real transcript into a test,
fixture, example or README: this repo is public. Run the suite on the oldest
and newest Python at hand; reading compressed Codex sessions takes a
different path before Python 3.14.

### copilot-plugin-cc

The directory is `copilot-plugin-cc/` for repo-level discoverability (mirrors the upstream `codex-plugin-cc` convention), but the plugin's manifest `name` is `copilot` — that's what governs the `/copilot:*` slash-command namespace and the `/plugin install copilot@tng-toolbox` handle. Don't conflate the two.

```bash
# Bash integration tests (use a mock copilot binary at tests/mocks/copilot)
bash copilot-plugin-cc/tests/test_copilot_jobs.bash
```

The mock honors `MOCK_DELAY`, `MOCK_EXIT`, `MOCK_OUTPUT`, `MOCK_SHARE_OUTPUT`, `MOCK_VERSION` — no real Copilot CLI or GitHub auth required.

## Developing a plugin locally

```bash
# Install one plugin into the current Claude Code session
claude --plugin-dir ./chronicle
```

Hook scripts must reference `${CLAUDE_PLUGIN_ROOT}` (not relative paths) — see `chronicle/hooks/hooks.json`.

## Architecture notes that aren't obvious from the tree

### Copilot plugin: single-dispatcher architecture

Every slash command and the rescue subagent invoke one entry point — `scripts/copilot-companion.sh <subcommand> [args]`. Sub-libs in `scripts/lib/` own each subcommand:

- `lib/common.sh` — binary discovery, prompt-template loading (with `{{KEY}}` substitution), env helpers
- `lib/check.sh` — `cmd_setup`
- `lib/run.sh` — `cmd_review`, `cmd_adversarial_review`, `cmd_plan` (synchronous)
- `lib/jobs.sh` — `cmd_rescue` (sync via `--wait`, async by default), `cmd_status`, `cmd_result`, `cmd_cancel`, `cmd_list`, `cmd_cleanup`

This mirrors codex-plugin-cc's `codex-companion.mjs`. The `task` subcommand still aliases to `rescue` for back-compat.

Prompts live in `prompts/` (`review.md`, `adversarial-review.md`, `plan.md`, `stop-review-gate.md`) and are loaded by `copilot_load_prompt`. Don't inline prompt text in the slash-command markdown — those files are user-facing UX.

### Copilot's async-job lifecycle

`/copilot:rescue` (default mode) shells out to `copilot -p "<prompt>" --no-ask-user --share <path>` in the background under `setsid`, captures the supervising PID, and returns a `JOB_ID`. State lives under `${COPILOT_PLUGIN_LOGDIR:-${TMPDIR:-/tmp}/copilot-plugin}/jobs/<JOB_ID>/`:

- `pid` — supervisor PID (process-group leader)
- `meta` — KEY=value: task, model, started_at, share_path
- `log` — combined stdout/stderr
- `share.md` — Copilot's `--share` transcript
- `exit_code` — written by `_run-job.sh` when copilot exits

**Status is derived, not stored.** `cmd_status` checks for `exit_code` first, then `kill -0 PID`, else "unknown". Don't add a status-file; the absence of one is what makes the logic crash-safe (no reaper needed).

**Cancel uses negative-PID signaling** (`kill -TERM -- -$PID`) which only works because the supervisor was launched under `setsid`. If you refactor the dispatch path, preserve `setsid` or cancel will orphan Copilot's tool subprocesses.

`--wait` runs Copilot synchronously and streams output — no JOB_ID is created. The companion script silently strips `--wait`/`--background` from its own argv: those are slash-command-level controls, not Copilot CLI flags.

### Stop-hook review gate (opt-in)

`hooks/hooks.json` registers a `Stop` hook that runs `scripts/stop-review-gate-hook.sh`. The hook is **gated on `COPILOT_STOP_REVIEW=true`** — unset by default, no-op when off. When on, it pulls the previous assistant turn from the session transcript, sends it to Copilot via `prompts/stop-review-gate.md`, and reads the response.

The verdict scan is intentionally **forgiving** — it finds the first line starting with `ALLOW:` or `BLOCK:`, not the literal first line. Real Copilot output often has preamble; a strict first-line check would silently fail. Don't tighten this back to literal-first-line.

`SessionEnd` runs `scripts/session-cleanup-hook.sh`, which calls `companion cleanup` to remove finished jobs older than `COPILOT_JOB_RETENTION_DAYS` (default 14). Always exits 0 — a cleanup hiccup must never block session shutdown.

### Subagent forwarder pattern

`/copilot:rescue` invokes the `copilot:copilot-rescue` subagent (in `agents/copilot-rescue.md`) via the `Agent` tool. The subagent is a **thin Bash forwarder** — exactly one `companion-script rescue …` call, then return stdout verbatim. It has access to `copilot-cli-runtime` and `copilot-result-handling` skills (both `user-invocable: false`). The result-handling skill includes a **CRITICAL: STOP** rule: never auto-apply review fixes; always ask first. Don't loosen this.

### Copilot CLI flag pitfalls

- **`--continue` / `--resume` / `--effort` / `--name` DO exist** as global Copilot CLI flags (corrected at v0.3.0 — earlier versions of this CLAUDE.md said otherwise). They're documented globally but the official `-p` programmatic-mode examples don't show them in use, so the companion *forwards* them and we surface a "may not be honored in `-p` mode by every CLI version" caveat in user-facing docs. Don't go back to claiming they don't exist.
- **`--no-ask-user` is mandatory** for any programmatic invocation, otherwise Copilot may hang waiting for input that won't come. The companion adds it automatically.
- **Don't fall back to `gh copilot`** — that's a separate, older product (the suggest/explain extension), not the agentic CLI.
- **Auth env-var precedence is fixed by Copilot CLI itself**: `COPILOT_GITHUB_TOKEN` > `GH_TOKEN` > `GITHUB_TOKEN`. Match this in any new check logic.
- **Classic PATs (`ghp_...`) are rejected** by Copilot CLI auth. Only fine-grained PATs (`github_pat_...`) with the *Copilot Requests* permission, or OAuth tokens, work. Don't use `ghp_...` as an example token anywhere.
- **`-s` / `--silent`** is the documented best practice for `-p` invocations that pipe output. Sync read-only commands (`review`, `adversarial-review`, `plan`) auto-add it; `rescue` does NOT (we want full transcript in the log).
- **Tool-permission patterns are richer than a comma list**: `shell(git:*)`, `read(.env)`, `write(src/*.ts)`, `url(github.com)`, `ServerName(tool)`. The companion forwards the whole pattern verbatim via `--allow-tool=<pattern>`.

### session-recall: the script lives inside the skill

`skills/session-recall/scripts/session_recall.py` sits under the skill, not in
a top-level `scripts/`, because `SKILL.md` reaches it through
`${CLAUDE_SKILL_DIR}`, which Claude Code replaces with the skill's own folder
(checked with `claude --plugin-dir ./session-recall -p ...`: the session ran
the script by its real path). There are no hooks: the index refreshes when it
is used, behind a file lock, so many sessions can search at once. A search
does not wait on another session's refresh, with one exception: the very
first build, because a half-built index answers "not found" for things that
are there.

- **The index must mirror the transcripts.** A transcript that disappears is
  removed at the next refresh. That also keeps a Codex rollout from being
  listed twice after Codex compresses it and its file name changes.
- **Worker processes are never forked, and import the module by name.** A
  forked worker inherits the open lock file; when the indexing process was
  killed, idle workers held the lock for good and the index silently stopped
  updating (found in review, reproduced on 3.11). Workers start through
  `forkserver` or `spawn` and exit when their parent is gone. Tests therefore
  put the script's folder on `sys.path`; loading it by file location breaks
  the pool.
- **A refresh prunes only under the folders it listed.** Otherwise two
  configuration folders sharing the default index delete each other's
  sessions, and a folder that is unmounted for a moment loses its own.
- **Codex records a typed prompt twice and injected text once.** A user-role
  `response_item` is a typed prompt only when a `UserMessage` event with the
  same text confirms it; everything else in that role (environment context,
  AGENTS.md, plugin lists, a guardian subagent's brief) is indexed as
  `context`. On one machine 578 of 788 user-role records were injected.
  `session_meta.id` is the thread and `session_id` the root thread, which a
  subagent shares with its parent: index by `id`.
- **Change what is indexed, raise `SCHEMA_VERSION`.** An index from another
  layout is emptied and rebuilt at the next refresh. The full-text table
  mirrors `messages(tool, text)`; its `'delete'` rows must carry both.
- **Freshness is per transcript folder**, not per index, or a busy folder
  keeps a second one stale for ever.
- **Worker start-up can fail with a plain `PermissionError`** (a sandbox
  that forbids the forkserver socket), not only `BrokenProcessPool`. Both
  fall back to one process. Tests that need real workers skip there.
- **`sql` is fenced twice:** the statement must start with `SELECT` or
  `WITH`, and an authorizer denies everything but reads. The read-only
  connection alone lets `VACUUM INTO` write a full copy of the index
  anywhere.
- **Why keyword search and no embeddings:** `session-recall/README.md`, "Why
  plain search". Do not add a vector store without a trial that beats it.

### pii-guard: statements, not substrings

`scripts/pii-guard.py` must not go back to "value anywhere plus URL anywhere".
A replay of real transcripts showed that rule refusing commit messages with a
claude.ai session link, local board posts whose JSON mentions github.com, and
markdown notes that say "curl". The rule is per statement: only a statement
that makes a request (network tool, `gh`, wrapping function, interpreter whose
code calls an HTTP library) is checked, against its own targets.

- **An unresolved target is never safe.** `curl "$TARGET"` with an unknown
  variable, or any argument that is neither a URL nor a bare host, is refused
  even if a safe URL appears elsewhere in the command; other URLs only make
  the reason more specific. Rerouting options (`-x`, `--resolve`,
  `--connect-to`, `*_proxy=`) are targets, not skipped values. Hitting the
  follow-depth limit fails closed.
- **Only a top-level `url` clears an MCP call,** and only when no other URL in
  the input is unsafe and no key names a recipient or endpoint. A link inside
  an email body or a document is content and must not vouch for the call.
- **Each program has its own option table** (`CURL_*`, `WGET_*`, `HTTPIE_*`),
  copied from `curl --help all` and `wget --help` on the versions named
  beside them. A shared table let wget's `-O <file>` swallow a curl target.
  When curl or wget gain options, regenerate the tables from `--help`; an
  option missing from a table is read as a flag, so its value becomes a
  positional target (fails closed). Short clusters are walked as getopt
  does, so `-sxhost:8080` is a proxy. Long-option prefixes are deliberately
  not expanded: doing it right needs every flag, and guessing let a flag
  swallow a target. For wget and httpie, an unknown long option that starts
  a value option's name (`--input` for `--input-file`) is unresolved. Files the request reads its targets from (`wget -i`,
  `curl -K`) are always unresolved, since they can change before the run.
- **httpie is `[METHOD] URL [ITEM...]`** with METHOD any all-letters first
  word followed by another word, exactly as httpie decides. Items are skipped
  only when their key has no dot.
- **A parser is never complete.** Every review round found another
  differential between this parser and the real tools. The defaults that
  matter are the fail-closed ones: unknown argument, unknown target, option
  value that is a URL, too-deep nesting, all refuse when a value is present.
- **`gh` targets one host** (`$GH_HOST` or github.com). URLs in `--body` text
  are content, not targets.
- **The deny reason never contains the value.** Transcripts are stored and
  sometimes published (chronicle notes), so the reason names the label only.
- **Detected values survive a broken config.** A config that fails to parse
  is reported and ignored; the account and git emails stay protected.
- **The guard flags its own source.** The script and tests contain
  `emailAddress` and `urllib` as text, so with the hook enabled, edits to them
  need an `allow_paths` entry.

### Chronicle's hook triggering

`hooks/hooks.json` registers a `PostToolUse` hook on **every Bash call**. The first thing `scripts/chronicle.sh` does is gate on `^\s*git\s+commit` — everything else exits 0 immediately. Don't move the gate or the hook will do work on every Bash invocation.

### Session-transcript lookup is fragile on purpose

`chronicle.sh` finds the session JSONL by, in order:
1. `$HOME/.claude/projects/*/<SESSION_ID>*.jsonl` (most reliable)
2. Newest `.jsonl` under the project-slug dir (slug = `cwd` with `/` → `-`, including the leading dash)
3. Newest JSONL newer than `.git/HEAD`, but **only if its path contains the project slug**

The cross-project guard in step 3 exists because a concurrent session in another repo could otherwise steal the note. Preserve this check if refactoring.

### Transcript formatting (`scripts/format-transcript.py`)

- Reads Claude Code JSONL from stdin. JSONL envelopes wrap the real message under `message.role` / `message.content` — `_parse_messages` unwraps this. New fields should preserve both shapes.
- `--since <unix_ts>` filters to messages after the previous commit, but the code deliberately looks **backward** past `--since` to include the triggering human prompt when the window has no human prompt in it. That back-scan is load-bearing — a session where the prompt was issued before the prior commit would otherwise look purposeless.
- Tool calls are one-line summaries (`summarize_tool`). Add a branch there for any new tool name; the default `[<Tool>]` fallback is only a safety net, and some tools (TaskCreate, TaskUpdate, AskUserQuestion, tool_result) are explicitly silenced by returning `None`.
- Secret redaction runs before anything is written. `SENSITIVE_PATH_PATTERNS` redacts file *contents* for sensitive paths; `SECRET_VALUE_PATTERNS` replaces matches inline. Both run on Bash command text and command output excerpts, not just on message bodies.

### Config file location

Chronicle reads `.chronicle/config` at repo root. The legacy location `.chroniclerc` is still sourced as a fallback — keep both code paths when editing config handling until legacy support is removed.

### Output modes

`CHRONICLE_MODE` is one of `notes`, `log`, `both`. The script validates this early and exits 0 (not 1) on an invalid value so Claude Code doesn't treat a misconfigured hook as a tool failure.

## Conventions (from CONTRIBUTING.md)

- **Shell**: `set -euo pipefail`, shellcheck-clean.
- **Python**: 3.8+, **no external dependencies** — the format script runs with whatever ships with the user's Python.
- **One plugin, one concern.** Don't bundle features across plugins.
- **Logic in `scripts/`**, not inside JSON strings in hook or command definitions.
- Each plugin version-bumps independently in its own `plugin.json`. Record changes in the top-level `CHANGELOG.md` under the plugin's section.

## Before editing

- If you change user-visible behavior, update the plugin's `README.md`, the `chronicle-setup` skill (for chronicle), and `CHANGELOG.md`.
- If you change `format-transcript.py` or `chronicle.sh`, run chronicle's test suites above before committing.
- If you change anything under `copilot-plugin-cc/scripts/`, `prompts/`, or `hooks/`, run `bash copilot-plugin-cc/tests/test_copilot_jobs.bash` before committing.
- For copilot, also keep the `DESIGN.md` naming/architecture sections and the corresponding `CHANGELOG.md` entry in sync.
