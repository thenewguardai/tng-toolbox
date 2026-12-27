# Roadmap

Where tng-toolbox is headed. The collection focuses on **provenance, transparency, and developer workflow** for AI-assisted coding.

## Shipped

- **chronicle** v0.2.0 — git-notes provenance for AI conversations
- **pii-guard** v0.2.0: refuse tool calls that would send the user's personal details to an outside service
- **session-recall** v0.1.0: a skill and a local full-text index for recalling what past Claude Code and Codex sessions said, decided or ran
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

## Mods (function-hook plugins)

Recorded 2026-10-05 from a review of the mods API (Claude Code 2.1.289, `claude plugin`
function hooks, early access) against four months of session transcripts. A mod is a
plugin whose `hooks/hooks.json` names a TS/JS module that runs inside the engine:
`on(event, matcher, ($, e, next) => ...)`, with panes, bands, toasts, registered
commands, `$.session.messages()`, `$.session.usage()`, `$.model.complete`, `$.store`,
`$.clock`, `$.http.fetch`, and `$.process.run`. The API moves between releases, so every
shipped mod pins the engine version it was built against in its README and keeps a
classic-hook fallback where one exists.

Nothing below is started. The list is a menu to pick from, roughly in the order the
evidence argued for.

### Design principles for every mod in this marketplace

- **Nothing site-specific is hardcoded.** Service URLs, ports, API keys, directory
  names, thresholds, and model aliases come from `userConfig` in `plugin.json` (with
  sane defaults) or from environment variables the README names. A mod that assumes
  one person's tailnet, board, wiki, or tmux layout does not belong here; it belongs in
  that person's private config repo and consumes these mods as dependencies.
- **Fail open.** A hook that cannot parse its input lets the call through and logs why
  (`$.ui.log`). A guard that wedges a session is worse than no guard.
- **Deny with the fix in the reason.** When a mod refuses a tool call, the deny text
  carries exactly what the model should do instead, so the retry succeeds unattended.
- **Classic fallback where it matters.** Hooks run in `-p` mode but draw nothing there;
  anything load-bearing (chronicle's commit capture) keeps the shell-hook path alive
  until the mods API stabilizes.
- **Tests with `claude plugin test`**, validated with `claude plugin validate`, and
  type-checked with `tsc -p <mod>` before any version bump.

### Queue

1. **git-hygiene** (guard). `tool.call {tool:'Bash'}`: deny `git add -A`, `git add .`,
   `git commit -a`, and any `git stash` (configurable list); deny `git push` unless a
   session flag set by a registered `/allow-push` command is on. Optional deploy guard
   generalizing the author's `deploy-guard.py`: refuse a configurable deploy command
   (default `wrangler deploy`, `wrangler pages deploy`) when the targeted repo is dirty
   or `HEAD` is not at `@{u}`, resolved with `$.session.repo()` plus `git` via
   `$.process.run`, not by regex over `cd x && ...`. Evidence: 212 `git add -A`, 69
   `git add .`, 34 `git stash` across 694 sessions despite a written rule against them.
2. **ctx-budget** (band + status). `session.measure` drives an `AbovePrompt` band:
   context percent, rate-limit windows, cost; color flips at a configurable threshold
   (default 40 percent) with a `[Compact]` button that calls `$.session.compact` with
   the user's focus text, and toasts at configurable steps. Absorbs the roadmap's
   **burn-rate** idea. Evidence: `/compact` typed 66 times by hand; a 30 second polling
   status line doing what an event could.
3. **compact-focus** (the roadmap's **context-anchor**, re-platformed). `session.compact`:
   before the summarizer runs, gather the first prompt, every `AskUserQuestion` answer,
   and lines the user marked as decisions, and prepend them to `instructions`; after,
   `$.session.append` a meta note carrying the anchors. No side files, no
   PreCompact/PostCompact shell hooks.
4. **chronicle v2** (re-platform). `tool.call {tool:'Bash'}` matched on `git commit`,
   `await next(e)`, then on success read `$.session.messages()` and `$.session.id()`
   and write the note. Removes `chronicle.sh`'s three-step transcript lookup and the
   cross-project slug guard entirely. Keep the classic plugin for `-p` and older
   builds; the mod and the script share `format-transcript.py` via stdin.
5. **prose-hygiene** (guard). `tool.call {tool:['Write','Edit']}`: deny or rewrite
   configurable patterns in written content (default set: em and en dashes, a banned
   word list, stray non-ASCII in `.sh/.json/.yaml/.py/.ts`), scoped by path globs so an
   external project's conventions are left alone.
6. **long-run-wrapper** (guard + rewrite). `tool.call {tool:'Bash'}` with
   `run_in_background`: wrap the command with a configurable template (signal traps,
   pgid capture, completion marker, incremental log) via `next({...e, command})`, and
   nudge long-looking commands (configurable pattern) toward a named tmux session.
   Evidence: 526 background runs, each hand-wrapped or not at all.
7. **tool-output-diet** (`session.append {door:'tool-result'}`). Over a configurable
   size, keep head and tail, write the full text to a scratch file, append a pointer
   line. Pair with **model-router**: `agent.spawn` rewrites a configurable subagent type
   map (for example `general-purpose` to a Sonnet-backed type unless the prompt matches
   a review pattern). Evidence: 262 of 428 spawns used `general-purpose`.
8. **sudo-router** (guard). Deny `^\s*sudo` with a reason that says to present the
   step as a block for the user to run in another terminal. Trivial; ships with
   git-hygiene if it does not earn its own plugin.
9. **copilot jobs pane** (view over the existing copilot plugin). `/copilot:jobs` opens
   a pane listing jobs under the log dir with status derived exactly as `cmd_status`
   does, and a `[Cancel]` button that sends `kill -TERM -- -PID` through
   `$.process.run`. No companion-script changes.
10. **scope-guard** and **commit-gate** (re-platformed from the Planned Plugins list).
    Scope lives in `$.state`; file checks are `tool.call` matchers with no shell
    parsing; commit-gate hooks the same `git commit` match as chronicle v2 and reads the
    staged diff through `$.process.run`.
11. **wakeup-chain** (timer). While a background task is live and the session is idle
    past a configurable interval, `$.clock.every` plus `$.prompt.submit` a resume check;
    `$.store` keeps the task list across restarts. The generic half of a private
    "resume-reminder chain"; the private half (which tasks, which board) stays in the
    user's own config.
12. **mod-kitchen-sink** (learning plugin, experimental). One demo plugin that exercises
    as much of the mods surface as is practical in a single readable module: a pane
    with buttons and an input, a band, status and toast, a registered slash command and
    a registered tool, a `tool.call` deny and a rewrite, a `prompt.submit` rewrite, a
    `session.compact` instruction, `session.measure`, `$.state` atoms with a contract,
    `$.store`, `$.clock.every`, `$.model.complete` on haiku, `$.process.run`,
    `$.http.fetch` against a configurable URL, `$.audio.play`, and a `*.test.ts` per
    hook. Each hook is a self-contained, commented section so the file reads as a tour.
    Not a product; a teaching artifact and the reference the other mods crib from.
    Versioned against the engine build it was written on, since the API is early access.

### Private, not here

Ideas that assume one person's board, wiki, tmux layout, or serving stack (a Kanban
pane, wiki recall on prompt submit, a fleet and VRAM pane, a lab-notebook capture for
articles) are recorded in that person's config repo roadmap, not in this marketplace.
If one generalizes (a Kanban pane over any REST board, say), it comes back here with
its endpoints in `userConfig`.

## pii-guard Improvements

- **Browser form fills by page.** `form_input` and typing carry a tab id, not a
  URL, so v0.1.0 refuses any fill holding a protected value unless the tool is
  in `allow_tools`. Track each tab's last known URL (from `navigate` input and
  `tabs_context` results) so fills on your own sign-up pages (a `safe_hosts`
  entry) pass and others are refused. Stale URLs after a click are the risk to
  design around.
- **Run-time sources beyond git.** A program that reads an address from a
  config file or database at run time is not seen. Option: a `sources` list of
  files whose reads, in a command that also makes a request, count as a value.
- **A broken config file.** The guard fails closed since v0.2.0, but a config
  that cannot be parsed is still ignored with a note on stderr, which leaves
  only the detected emails protected. Decide whether that should refuse too.
- **Its own tests.** The guard refuses `python3 -m unittest` on its own test
  file, because the sample commands in it look like a program that sends an
  identity.
- **A per-call override for non-Bash tools**, if `allow_tools` and
  `allow_paths` prove too coarse in practice.

## Chronicle Improvements

Planned enhancements for future chronicle releases:

- **Hardened commands (Option B):** Script-backed commands alongside the current model-interpreted versions for deterministic output
- **Auto-activation guard:** Use a more granular flag when the plugin system supports "model-interpreted but not auto-triggered"
- **Log cleanup:** Configurable age limits or archival for old session logs in `.chronicle/log/`
- **Team workflows:** Documentation and tooling for shared note workflows (fetch/push patterns, CI integration)
