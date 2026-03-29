# Changelog

All notable changes to tng-toolbox plugins are documented here. Each plugin tracks its own version in `plugin.json`.

## chronicle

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
- Tool call summarization for Read, Bash, Write, Edit, Grep, Glob, Agent, WebSearch, WebFetch, Skill, NotebookEdit
- Truncation with head/tail split for large transcripts
- Per-repo configuration via `.chroniclerc`
