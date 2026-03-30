# Changelog

All notable changes to tng-toolbox plugins are documented here. Each plugin tracks its own version in `plugin.json`.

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
