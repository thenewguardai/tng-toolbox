# Changelog

All notable changes to tng-toolbox plugins are documented here. Each plugin tracks its own version in `plugin.json`.

## session-recall

### 0.1.0 (2026-12-14)

First release. A skill and a local full-text index for finding what was
said, decided or run in past Claude Code and Codex sessions, built after a
trial in which plain search over the raw transcripts recalled as much as a
dedicated session search engine, and an index made it about three times
faster.

- `session_recall.py` (Python standard library, SQLite FTS5): `search`,
  `show`, `sql`, `stats`, `refresh`. Indexes what was typed and written, tool
  calls with their names and input, the start of each tool result,
  compaction summaries and subagent transcripts; leaves out thinking blocks
  and request metadata.
- In Codex sessions, `--role user` is what was typed: user-role records the
  harness wrote (environment context, AGENTS.md, a subagent's brief) are
  indexed as `context`. A Codex subagent has its own id and points at its
  parent.
- Refreshes itself on use when older than five minutes, behind a lock, so
  no session waits on another's refresh (only on the very first build);
  removes transcripts that are gone from the folders it reads, so two
  configuration folders can share one index, each with its own age; falls
  back to one process when worker processes cannot start; a refresh that is
  killed leaves no lock behind; an index from an earlier layout is rebuilt.
- Reads zstd-compressed Codex sessions with Python 3.14 or the `zstd`
  command, and reports how many it skipped when it has neither.
- The index is readable by its owner only and never leaves the machine;
  `sql` runs one `SELECT` and cannot write or attach a file.
- The skill tells Claude when to search, how to cite the session, and how to
  search the raw files when the index cannot be used.

## pii-guard

### 0.2.0 (2026-12-27)

**Changed:** the guard now fails closed. Before, a missing script, a crash, a
timeout or an internal error let the call through unchecked.

- The hook entry sets `"onFailure": "block"` (Claude Code 2.1.295 or later;
  older versions ignore it).
- An internal error refuses the call it was checking and names the error type,
  never its message, which can quote the call.
- If `python3` is not on your `PATH`, every checked call is refused.
  `claude plugin disable pii-guard@tng-toolbox` turns the guard off.
- Replayed over 329,355 recorded tool calls before the change: no crash.

### 0.1.0 (2026-10-30)

First release. A `PreToolUse` hook that refuses tool calls that would send
the user's personal details to an outside service, built after an audit found
the Claude account email in 75 commands to outside hosts (60 in curl
User-Agents, mostly SEC EDGAR, plus news sites and anthropic.com; 15 as
`mailto=`/`email=` query parameters), all made while Claude Code's own "never
send it" instruction was in the context.

- Protects the account email and `git config user.email` with no setup;
  `values` and `patterns` in `~/.config/pii-guard/config.json` add the rest.
- Bash commands are split into statements and only requests are checked:
  network tools, `gh`, functions that wrap them, and interpreters whose code
  calls an HTTP library (inline or a script file on disk). Shell variables,
  functions, pipes, heredocs, `for` loop targets, `bash -c`, `eval` and `ssh`
  are followed. Commit messages and notes that mention curl next to an
  address pass.
- Targets include bare hosts and rerouting (`-x`/`--proxy`, `--resolve`,
  `--connect-to`, `*_proxy=`); any target that cannot be worked out makes the
  request unsafe, a safe URL elsewhere never clears it, and nesting past the
  follow limit fails closed. Arguments are parsed with per-program option
  tables taken from `curl --help all` (8.18.0) and `wget --help` (1.25.0),
  short clusters as getopt reads them, httpie's `[METHOD] URL [ITEM...]` by
  its own method rule, wget's `-e` commands (proxy names normalised as wget
  does; unknown commands unresolved), wget's `-i` file and curl's `-K`
  config as always unresolved (either can change between the check and the
  run), long options never expanded from a prefix (an unknown `--name=value`
  is unresolved, a shortened wget or httpie value option is unresolved, and
  the word after any other unknown `--name` stays a target), and
  any option value that is a URL as a target. MCP calls are cleared only by a safe top-level
  `url` with no other unsafe URL and no recipient or endpoint field, and
  `allow_paths` matches the resolved path.
- Code files are checked when written, so a fetch script is refused before
  it ever runs. WebFetch URLs, WebSearch queries and every MCP tool input are
  checked too.
- Denials name the kind of value (never the value) and carry the fix: the
  configured `contact`, or no contact. `PII_GUARD=allow` sends anyway;
  `allow_tools`, `allow_paths` and `safe_hosts` cover the standing cases.
- Replayed against every recorded tool call on the audited machine: refuses
  each request the audit confirmed as a leak (SEC EDGAR, anthropic.com,
  Crossref, comics.org) and none of the commit messages, local board posts
  or note writes that a plain "address plus URL" search flags.
- Verified on Claude Code 2.1.314: the deny holds in `-p` mode under
  `--permission-mode auto` and inside subagents.

## mod-kitchen-sink

### 0.1.0 (unreleased, 2026-10-05)

First cut of the teaching mod (Claude Code function hooks, written against
2.1.289). Not yet registered in the marketplace: it validates and type-checks
but has not been loaded live.

- Tours: lifecycle (`session.start`, command registration, the
  one-unmatched-hook rule), commands (`command.run`, `$.ui.open`), about
  (`Markdown`, the fallback tab), state (`$.state` atoms with a contract, an
  observe hook on `tool.call`), signals (`$.ui.status`, `toast`, `log`,
  `notice`, `ask`), band (`prompt.submit`, `turn.complete`, `AbovePrompt`,
  `options`).
- Layout forced by `claude plugin validate`: one owner per unmatched event,
  `$` passed only to same-file top-level functions, atoms declared in the file
  that reads them, matcher values as same-file literals. Recorded in the README.

## copilot

### 0.3.0 — 2026-04-30

Doc corrections + the features I previously claimed Copilot CLI didn't have.

**Corrections to v0.2.0 (we got these wrong)**

After reading the [comprehensive Copilot CLI command reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference) more carefully:

- `--continue` and `--resume[=VALUE]` **do** exist as global Copilot CLI flags, including `-n NAME` / `--name` for naming a session at start. The earlier "Copilot CLI's programmatic mode is one-shot, no resume" claim was based on a single (less complete) doc page and was wrong.
- `--effort low|medium|high` (alias `--reasoning-effort`) **does** exist. It's not Codex-only.
- The default model assertion was inconsistent across pages (Sonnet 4.5 vs Opus 4.5). We no longer hardcode a default; the docs are the source of truth.
- Classic personal access tokens (`ghp_...`) are **not supported** for Copilot CLI auth — only fine-grained PATs (`github_pat_...`) or OAuth tokens. The setup skill's `ghp_...` example was wrong; replaced with `github_pat_...` and `gh auth token`.

These corrections are propagated through `agents/copilot-rescue.md`, `skills/copilot-cli-runtime/SKILL.md`, `skills/copilot-delegate/SKILL.md`, `skills/copilot-setup/SKILL.md`, `DESIGN.md`, `README.md`, and `CLAUDE.md`.

**New flag support (forwarded to Copilot CLI)**

Every command — `review`, `adversarial-review`, `plan`, `rescue` — now passes through these flags:

- **Session continuity:** `--continue`, `--resume[=ID|name|prefix]`, `-n NAME` / `--name NAME`
- **Reasoning effort:** `--effort low|medium|high` (alias `--reasoning-effort`)
- **Fine-grained tool permissions** (repeatable, rich pattern syntax):
  - `--allow-tool 'shell(git:*)'`, `--allow-tool 'read(.env)'`, `--allow-tool 'write(src/*.ts)'`, `--allow-tool 'url(github.com)'`, `--allow-tool 'ServerName(tool)'`
  - `--deny-tool 'shell(git push)'` (deny takes precedence over allow)
  - `--available-tools` / `--excluded-tools` for whole-palette restrictions
- **Output destination:** `--share-gist` (publishes the session as a secret GitHub gist; companion suppresses its default `--share=<path>` when this is set)
- **Power-user flags** like `--no-custom-instructions` can be passed via direct invocation of `scripts/copilot-companion.sh`

Caveat surfaced in docs/skills: the official Copilot CLI programmatic-mode (`-p`) examples don't demonstrate `--continue`/`--resume`/`--name`/`--effort` in use. We forward them; if a particular Copilot CLI version doesn't honor them in `-p` mode, the user sees Copilot start a fresh session rather than fail.

**Polish**

- Sync read-only commands (`review`, `adversarial-review`, `plan`) now auto-add `-s` (`--silent`) so output is clean for verbatim relay — matches Copilot CLI's documented best practice for piping. `rescue` does *not* add `-s` (we want the full output preserved in the job log).
- `meta` file for backgrounded jobs now records `effort`, `name`, `resume`, `continue` alongside the existing fields, so `status` shows the full provenance.
- `copilot-setup` skill gains a section on the **custom-instructions hierarchy** (`~/.copilot/copilot-instructions.md`, `.github/copilot-instructions.md`, `.github/instructions/**`, `AGENTS.md`, etc.) so users know how to give Copilot project-specific context.

**Architecture**

- Flag parsing factored into `copilot_parse_common_flags` + `copilot_append_common_cmd_flags` helpers in `scripts/lib/common.sh`. Each `cmd_*` function in `lib/run.sh` and `lib/jobs.sh` is now a thin shell over the shared parser, which keeps flag behavior consistent across commands.
- Mock `tests/mocks/copilot` now echoes `ARGS=...` for flag-passthrough verification (the long `-p` value is masked as `<prompt>` to keep assertions focused).
- Test suite expanded to 71 cases — 20 new flag-passthrough tests covering `--resume` (both forms), `--continue`, `-n`/`--name`, `--effort`/`--reasoning-effort`, `--allow-tool`/`--deny-tool` rich patterns, `--share-gist` semantics, `-s` presence in sync commands and absence in rescue, `--read-only` suppressing `--allow-all-tools`, plus coverage for `--model` and `--add-dir`.

### 0.2.0 — 2026-04-30

Surface and naming aligned with [openai/codex-plugin-cc](https://github.com/openai/codex-plugin-cc) so muscle memory carries between the two plugins.

**Surface changes**
- Renamed `/copilot:task` → `/copilot:rescue` — name parity with codex-plugin-cc
- Added `/copilot:adversarial-review` — design-challenging review variant (questions assumptions, alternatives, real-world failure modes)
- Every command now accepts `--wait` / `--background` flags
  - When neither is given, review-style commands estimate diff size with `git diff --shortstat` and recommend a mode via `AskUserQuestion`
  - `plan` defaults to `Wait`; `rescue` lets the subagent decide based on task scope
- All commands gained `disable-model-invocation: true` and `allowed-tools` frontmatter — prevents accidental auto-firing and tightens scope

**New plugin assets**
- `agents/copilot-rescue.md` — subagent forwarder that the new `/copilot:rescue` slash command invokes via the `Agent` tool
- `skills/copilot-cli-runtime/SKILL.md` *(internal, `user-invocable: false`)* — runtime Bash contract for the rescue subagent
- `skills/copilot-result-handling/SKILL.md` *(internal)* — output presentation rules; encodes the **CRITICAL: STOP** policy preventing auto-application of review fixes
- `prompts/` directory — extracted prompt templates (`review`, `adversarial-review`, `plan`, `stop-review-gate`) with `{{KEY}}` substitution; companion loads them at runtime
- `hooks/hooks.json` — opt-in `Stop` review gate (gated on `COPILOT_STOP_REVIEW=true`) and `SessionEnd` stale-job cleanup
- `scripts/stop-review-gate-hook.sh`, `scripts/session-cleanup-hook.sh`

**Architecture refactor**
- Single dispatcher (`scripts/copilot-companion.sh`) replaces the per-feature standalone scripts (`copilot-run.sh`, `copilot-job.sh`, `copilot-jobs.sh`, `copilot-check.sh`)
- Sub-libs in `scripts/lib/` (`common.sh`, `check.sh`, `run.sh`, `jobs.sh`) own each subcommand
- Mirrors codex-plugin-cc's `codex-companion.mjs` structure (in shell, not Node)
- Job state model (pid + meta + log + share.md + exit_code) preserved unchanged

**Quality**
- Stop-hook verdict scan is forgiving: finds the first line starting with `ALLOW:` / `BLOCK:` instead of requiring it to be literally line 1, so real Copilot preamble doesn't silently fail the gate
- New `cleanup` subcommand removes finished job dirs older than `COPILOT_JOB_RETENTION_DAYS` (default 14); running jobs are always skipped
- Test suite expanded to 51 cases covering the new dispatcher, rescue/wait modes, adversarial-review, prompt-template substitution, and both hook scripts

**Compatibility**
- The companion's `task` subcommand still aliases to `rescue` for any external scripts still using the old name

### 0.1.0 — 2026-04-29

Initial release.

**Features**
- `/copilot:setup` — verify Copilot CLI install, Node version (>= 22), and GitHub auth
- `/copilot:review` — synchronous read-only code review of branch diffs
- `/copilot:plan` — synchronous read-only implementation planning
- `/copilot:task` — asynchronous background dispatch; returns a JOB_ID immediately
- `/copilot:status`, `/copilot:result`, `/copilot:cancel` — manage backgrounded jobs
- `copilot-delegate` skill — auto-routes "ask Copilot to ..." to `/copilot:task`
- `copilot-setup` skill — install/auth troubleshooting guidance
- Process-group-aware cancel: SIGTERM the whole `setsid`'d group, escalate to SIGKILL after 1s
- Job state persisted under `${TMPDIR:-/tmp}/copilot-plugin/jobs/<JOB_ID>/` (pid, meta, log, share transcript, exit code)
- `--share` markdown transcript captured per-job for `/copilot:result`
- Integration test suite using a mock `copilot` binary — 26 cases covering sync, async, cancel, and check flows

**Design corrections (vs. brainstorm sketch)**
- Removed nonexistent `--continue` / `--resume` session flags — Copilot CLI's programmatic mode is one-shot, not resumable
- Added required `--no-ask-user` (otherwise programmatic mode hangs on tool prompts)
- Dropped `gh copilot` binary fallback (different product — the older suggest/explain extension)
- Did not hardcode a model list — `--model` is passed through unmodified

## chronicle

### 0.2.0 — 2026-03-30

**Features**
- Per-session log files: `.chronicle/log/YYYY-MM-DD_topic_sessionid.md` instead of a single `log.md` — prevents unbounded growth, groups commits by session
- Per-message timestamps: `HH:MM (+elapsed)` on every line
- Trigger prompt lookback: includes the human prompt that started the work, even when it predates the commit window
- Tool result excerpts: one-line output summaries (e.g., `[$ npm test] → Tests: 62 passed`)
- Secret redaction: API keys, tokens, connection strings, and sensitive file reads are automatically redacted before writing

**Bug fixes**
- Handle Claude Code's nested JSONL envelope format (`message.role`/`message.content`)
- Fix project slug derivation (leading `/` → `-` to match Claude Code's directory naming)
- Fix Agent tool field name (`prompt`/`description` instead of non-existent `task`)
- Fix truncation hint to use full ref path `refs/notes/chronicle-full`
- Fix `is_human_prompt` to check role (was matching assistant messages)
- Filter tool result user messages from output (system responses, not human prompts)

**Improvements**
- Removed `disable-model-invocation` from commands (they require model interpretation)
- Replaced `sleep 0.3` with retry-on-failure for HEAD resolution
- Session fallback validates JSONL path contains project slug (prevents cross-project matches)
- Reduced blanket `|| true` usage; explicit error handling where failures should abort
- Config file renamed `.chronicle` → `.chroniclerc` (avoids conflict with `.chronicle/` log directory)
- Mode validation with clear error message for invalid `CHRONICLE_MODE` values
- Added handlers for WebSearch, WebFetch, Skill, NotebookEdit; silenced TaskCreate, TaskUpdate, AskUserQuestion
- `CHRONICLE_FULL` warning strengthened in docs (unredacted, potentially sensitive)

### 0.1.0 — 2026-03-29

Initial release.

**Features**
- Automatic conversation capture via PostToolUse hook on `git commit`
- Formatted transcripts attached as git notes (`refs/notes/commits`)
- Rolling log file mode — append conversations to `.chronicle/log.md`
- Configurable output: `CHRONICLE_MODE=notes|log|both`
- Optional full JSONL transcript storage (`CHRONICLE_FULL=true`)
- Conversation scoped to "since last commit" to prevent redundancy
- Three commands: `/chronicle:show`, `/chronicle:search`, `/chronicle:stats`
- Setup skill for configuration and troubleshooting
- Tool call summarization for Read, Bash, Write, Edit, Grep, Glob, Agent
- Truncation with head/tail split for large transcripts
- Per-repo configuration via `.chroniclerc`
