# session-recall

Find what was said, decided or run in past Claude Code and Codex sessions.

Every session already leaves a transcript on disk. session-recall builds a
local full-text index over those files and gives Claude a skill that says
when to search it and how to cite what it finds. No memory layer, no
embeddings, no service: one SQLite file and the Python standard library.

```
> which session changed the export job's retry limit, and why?

  Skill(session-recall) -> search "export retry limit" -> show 1a2b3c4d --seq 120
  "Raised from 3 to 5: the upstream API was returning 503 for about 40 seconds
   during its nightly restart. Session 1a2b3c4d, ~/work/exporter, 2026-07-17."
```

## Install

```
/plugin marketplace add thenewguardai/tng-toolbox
/plugin install session-recall@tng-toolbox
```

Nothing to configure. The first search builds the index (about 15 seconds
for 4,000 transcripts on a desktop CPU); after that a search first picks up
new and changed transcripts when the index is more than five minutes old.

Requirements: Python 3.8 or later with SQLite FTS5 (the builds from
python.org, Homebrew and the Linux distributions have it). Tested on Python
3.11, 3.12 and 3.14 on Linux. Codex compresses older sessions with zstd;
reading those needs Python 3.14 or the `zstd` command, and the tool says how
many it skipped when it has neither.

## Use

Ask Claude a recall question in ordinary words; the skill loads when the
question is about past sessions. Or run the script yourself (the path below
is inside the installed plugin):

```bash
RECALL="$(ls -d ~/.claude/plugins/cache/tng-toolbox/session-recall/*/ | tail -1)skills/session-recall/scripts/session_recall.py"

python3 "$RECALL" search "words to find"                 # best match first, JSON lines
python3 "$RECALL" search "retry backoff" --project my-app --since 2026-10-01 --role user
python3 "$RECALL" show 1a2b3c4d --seq 120 --context 3    # messages around a hit; an id prefix is enough
python3 "$RECALL" sql "SELECT project, count(*) AS sessions FROM sessions GROUP BY project ORDER BY 2 DESC"
python3 "$RECALL" stats                                  # what the index holds, how old it is
python3 "$RECALL" refresh                                # update now; --full re-reads everything
```

`search` matches every word, stemmed, and falls back to any word when
nothing has them all. Filters: `--project`, `--since`, `--until`, `--role`
(`user`, `assistant`, `tool_use`, `tool_result`, `summary`),
`--no-subagents`, `--limit`. `--raw` passes the query to SQLite FTS5
unchanged for phrase and NEAR queries.

## What gets indexed

| Kept | Left out |
|---|---|
| What you typed and what the assistant wrote | Thinking blocks |
| Every tool call with its input, up to 4,000 characters | Request metadata and attachments (most of a transcript's bytes) |
| The first 2,000 characters of each tool result | The rest of long tool output |
| Compaction summaries | |
| Subagent transcripts, linked to their parent session | |
| In Codex sessions, text the harness adds in your name (environment context, AGENTS.md, a subagent's brief), as role `context` | |

Each session's title, working directory and timestamps are stored beside its
messages and come back with every hit. Full-text search covers the message
text and tool names; narrow by the rest with `--project`, `--since`,
`--until` or `sql`.

`--role user` means what a person typed. In a Codex session that is a prompt
Codex recorded as typed; the same transcript also holds user-role records
the harness wrote, and those are indexed as `context` so they cannot pass
for something you said. An older Codex rollout that has no typed-prompt
records is judged by the shape of the text instead (a leading tag or an
AGENTS.md header is `context`, the rest `user`), which is a best guess. A
Codex subagent is indexed under its own thread id, with its parent's id
beside it.

Sources: `~/.claude/projects` (or `$CLAUDE_CONFIG_DIR/projects`) and
`~/.codex/sessions` (or `$CODEX_HOME/sessions`). Whichever exists is used.

On one machine with 4,400 transcripts (24 GB on disk, six months of daily
use), the index is 0.9 GB after a full build and about 1 GB in daily use. A
full build took 17 to 36 seconds depending on what else the machine was
doing, a search under 0.1 seconds, and a refresh 0.1 seconds when nothing
changed. A transcript that changed is read again from its start, so a
refresh that picks up a few sessions in progress took 0.3 to 0.5 seconds.

Two configuration folders (two `CLAUDE_CONFIG_DIR`s, say) can share one
index: a refresh only removes transcripts that are gone from the folders it
was pointed at, and each folder has its own age, so one that the index has
not seen, or not lately, is read however recently another was refreshed.

An index written by an earlier layout of this tool is emptied and rebuilt at
the next refresh.

## Privacy

- The index is a copy of your transcripts' text. It lives at
  `~/.cache/session-recall/index.sqlite` (or under `$XDG_CACHE_HOME`), in a
  file only you can read. The tool creates its folder so that only you can
  enter it; a folder that already exists is left as you set it. Set
  `SESSION_RECALL_DB` to put the index elsewhere. Do not commit it or sync it.
- `sql` runs one `SELECT` and nothing else: it cannot change the index,
  attach another file or write a copy somewhere.
- Transcripts can contain anything typed or printed in a session, pasted
  keys included, and so can the index. Deleting the index file removes the
  copy; the transcripts are untouched.
- A transcript that is deleted (for example by Claude Code's retention
  cleanup) leaves the index at the next refresh.
- The script makes no network connection. What Claude quotes from a search
  goes into the conversation like any other tool output.

## Why plain search

We tried the alternatives before building this. On 20 recall questions about
real past sessions, each put to a fresh session: plain `grep` over the raw
transcripts answered 20 of 20 with the right session cited, a third-party
session search engine 19 of 20, and this index 20 of 20, in a third of the
wall time and with no slow outliers (median 14 seconds a question against 24
for grep, worst case 27 seconds against 297). A current model rewords its own
queries, so ranked keyword search is enough; what the index adds is speed,
filters and a stable way to cite. The skill also tells Claude how to search
the raw files when the index cannot be used.

## Limits

- Keyword search with stemming, not search by meaning. If a session used
  different words than your question, try the words it would have used.
- Long tool output is cut in the index; the transcript file has all of it,
  and `show` prints its path.
- The current session shows up in results a few minutes behind.
- The first search on a machine builds the index. Searches started by other
  sessions meanwhile wait for it, up to three minutes, and say so if it is
  still not ready. After that, a search never waits on another session's
  refresh: it uses the index as it is and says how old it is.
- Windows is untested. Without `fcntl`, two refreshes at once wait on
  SQLite's own lock.

## Tests

```bash
python3 -m unittest session-recall/tests/test_session_recall.py -v
```

Fixtures are synthetic. Never put real transcript text in a test: this repo
is public.
