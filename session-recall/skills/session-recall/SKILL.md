---
name: session-recall
description: >
  Search past Claude Code and Codex sessions on this machine for what was
  said, decided or run. Use when the user asks which session did something,
  what was decided and why, what value or command was used before, where a
  rule or idea came from, or says "we did this before", "find where I said",
  "what did we conclude about". Also use before re-deriving or re-researching
  something that may already have been worked out in an earlier session.
---

# Session recall

Every Claude Code and Codex session leaves a transcript on disk. This skill
searches them. It is for recalling from past sessions; a project's own docs,
git history and wiki are still the first place to look for what they cover.

## Search

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/session_recall.py" search "words to find"
```

Results are JSON lines, best match first: `session_id`, `parent_session_id`
(set for subagent transcripts), `source` (claude or codex), `project`, `cwd`,
`title`, `ts`, `role`, `tool`, `seq` and a `snippet` with the match between
`>>` and `<<`. The first line says how the query matched: `all` (every word)
or `any` (it fell back to any word because nothing had them all).

Words are stemmed, so "renamed" finds "rename". Use the words the session
would have used: a tool name, an error string, a file name, a number. If the
first try misses, change the words before changing the tool.

Narrow with:

- `--project PART` part of the working directory or project folder, for example `--project my-app`
- `--since 2026-10-01` and `--until 2026-11-01` (ISO dates; until is exclusive)
- `--role user` only what the person typed; also `assistant`, `tool_use` (tool names, commands and tool inputs), `tool_result`, `summary` (compaction summaries), `context` (text a Codex harness added in the person's name: environment, AGENTS.md, a subagent's brief)
- `--no-subagents` leave out subagent transcripts
- `--limit 20` more results (default 10)

## Read around a hit

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/session_recall.py" show SESSION_ID --seq N --context 3
```

Prints the messages before and after message `N` of that session, with the
transcript's `path`. The start of a session id is enough; if more than one
session starts that way, `show` lists them and you give more of the id.

## Anything else

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/session_recall.py" sql "SELECT ..."
```

One `SELECT` statement; anything else is refused. Tables: `sessions(session_pk, session_id,
parent_session_id, source, is_subagent, path, project, cwd, title, first_ts,
last_ts, message_count)` and `messages(session_pk, seq, ts, role, tool,
text)`, joined on `session_pk`; `messages_fts` is the full-text table (`rowid`
is `messages.id`). Useful for "which sessions ran in this folder last week"
or counting.

`stats` prints what the index holds and how old it is. `refresh` updates it
now; `refresh --full` re-reads everything.

## What the index holds, and what it does not

- What the person and the assistant wrote, every tool call with its input
  (cut at 4,000 characters), and the first 2,000 characters of each tool
  result. Thinking blocks and harness metadata are left out.
- It updates itself: a search first indexes new and changed transcripts when
  the index is more than five minutes old (`--max-age 0` asks for that now,
  `--no-refresh` skips it). The first run builds everything and can take a
  minute. A note on stderr says when another session was already refreshing
  and the search used the index as it was; an `error:` line with exit code 1
  means there is no finished index yet, so try again in a minute or search
  the raw files as described below. Neither means "not found".
- The current session is in the index too, a few minutes behind. Leave it out
  with `--until` or ignore its hits.
- A long tool output that was cut is still whole in the transcript file. Read
  it there (the `path` from `show`), with care: some transcript lines are
  hundreds of megabytes. Never `cat` a transcript or print whole lines; use
  `grep -o` with a bounded pattern, or a few lines of Python that slice.

## Answering

- Cite the source so it can be checked: project or working directory, date,
  session id.
- Prefer what the person said (`--role user`) for decisions and preferences;
  an assistant message is a claim made at the time, not a verified fact, and
  a `context` message is the harness speaking, not the person.
- If the sessions do not contain it, say so. Do not fill the gap from general
  knowledge and present it as recalled.
- Transcripts can contain secrets and personal details that were typed or
  printed in a session. Quote only what answers the question, and never send
  transcript text to an outside service.

## Without the index

If the script cannot run, search the files directly. Claude Code keeps one
folder per working directory under `~/.claude/projects/` (for example
`-home-me-my-app` for `/home/me/my-app`), one `.jsonl` file per session, and
subagent transcripts under `<session>/subagents/`. Codex keeps
`~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` (older ones compressed as
`.jsonl.zst`). `rg -l "distinctive words" ~/.claude/projects` finds the
files; then pull bounded matches with `rg -o ".{0,200}words.{0,200}"`.
