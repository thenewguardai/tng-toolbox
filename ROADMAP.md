# Roadmap

Where tng-toolbox is headed. The collection focuses on **provenance, transparency, and developer workflow** for AI-assisted coding.

## Shipped

- **chronicle** v0.2.0 — git-notes provenance for AI conversations
- **copilot** v0.3.0 — delegate work to GitHub Copilot CLI from Claude Code (review, adversarial-review, plan, rescue with `--wait`/`--background`, session continuity (`--continue`/`--resume`/`--name`), `--effort`, fine-grained `--allow-tool`/`--deny-tool` patterns, rescue subagent, opt-in Stop review gate, SessionEnd cleanup) — surface mirrors openai/codex-plugin-cc

## Planned Plugins

Roughly ordered by build sequence — earlier plugins create data or patterns that later ones depend on.

### scope-guard

A **PreToolUse hook** that watches for scope creep. Reads your initial prompt at session start, then on every Write/Edit, checks if the files being touched are drifting outside the original task. Warns Claude (via exit code 1 + stderr) when it's wandering.

**Key design points:**
- Lightweight check on every file-modifying tool call
- Compares current edits against the session's stated goal
- Warns rather than blocks — Claude can override with justification
- Useful for keeping focused sessions on large codebases

### session-recap

A **Stop hook** that runs when Claude finishes a task. Writes a structured markdown summary of the session to `.claude/recaps/YYYY-MM-DD-<topic>.md` in your project.

Unlike chronicle (which is commit-scoped and stored in git notes), session-recap captures sessions that don't result in commits — research, debugging dead ends, architectural discussions. A local work journal that writes itself.

**Key design points:**
- Triggers on session end, not on commit
- Captures the full session arc, not just the commit-relevant slice
- Markdown output with sections: goal, approach, outcome, open questions
- Local-only by default (`.claude/recaps/` can be gitignored)

### pr-narrator

A `/narrate` command that reads all chronicle notes on commits in the current branch (compared to main), plus the actual diff, and generates a PR description.

The conversation context makes it dramatically better than tools that only see the diff — it knows *why* you made each change, what alternatives were rejected, and what tradeoffs were considered.

**Key design points:**
- Reads chronicle notes across all branch commits
- Combines conversation context with the actual diff
- Outputs structured PR description (summary, changes, tradeoffs, test plan)
- Complements chronicle — chronicle captures per-commit reasoning, pr-narrator synthesizes it

### context-anchor

A **PreCompact/PostCompact hook** that preserves critical context through auto-compaction events. Context loss during compaction is one of the most common user pain points — essential decisions and constraints get discarded when the conversation is compressed.

**Key design points:**
- PreCompact: extracts key decisions, constraints, and current task state into structured markdown
- PostCompact: re-injects anchored context so Claude doesn't lose the thread
- Stores anchored context in `.claude/context-anchors/` for inspection
- Lightweight — adds minimal overhead to every compaction cycle
- Addresses a well-documented pain point with no existing packaged solution

### commit-gate

A **PreToolUse hook on Bash** (matching `git commit`) that reviews the staged diff before allowing the commit through. The natural complement to chronicle — chronicle records *why* after the fact, commit-gate ensures quality *before* the fact.

**Key design points:**
- Checks: does the diff match the stated intent? are there tests? are there leftover debug prints, TODOs, or hardcoded secrets?
- Returns exit code 1 with actionable feedback if something's off
- Configurable strictness levels (warn vs block)
- Works alongside pre-commit hooks, not a replacement — focuses on AI-session-specific quality signals

### session-handoff

A **SessionStart hook** that reads the most recent session-recap and injects it as context. When you start a new Claude Code session on the same project, you get a structured briefing of what happened last time.

**Key design points:**
- Depends on session-recap — reads from `.claude/recaps/`
- Injects a summary of the last session: what was worked on, what was accomplished, what's still open
- Creates project continuity across sessions without manual context-setting
- Respects session scope — only injects the most recent recap, not the full history

### burn-rate

A **PostToolUse hook** that tracks token usage patterns and provides in-session cost awareness. Rate limiting is the #1 user complaint in the Claude Code ecosystem — visibility alone reduces frustration.

**Key design points:**
- Lightweight tracking of tool call frequency and estimated token consumption
- Warns Claude (via stderr) when burn rate is trending high, nudging toward efficiency
- No external API calls — estimates based on local tool usage patterns
- Status output showing session cost trajectory
- External tools like `ccusage` exist but run outside the session; this is in-session awareness

### focus-mode

An **output style + hook bundle** for disciplined sessions. Combines scope-guard's drift detection with session-level controls for keeping work tight and focused.

**Key design points:**
- UserPromptSubmit hook that flags tangential requests before processing
- Output style that keeps responses terse and diff-focused
- Pairs with scope-guard for file-level drift detection
- A "senior engineer mode" — less explanation, more execution, stricter boundaries

## Chronicle Improvements

Planned enhancements for future chronicle releases:

- **Hardened commands (Option B):** Script-backed commands alongside the current model-interpreted versions for deterministic output
- **Auto-activation guard:** Use a more granular flag when the plugin system supports "model-interpreted but not auto-triggered"
- **Log cleanup:** Configurable age limits or archival for old session logs in `.chronicle/log/`
- **Team workflows:** Documentation and tooling for shared note workflows (fetch/push patterns, CI integration)
