# chronicle

**Git knows what changed. Chronicle preserves why.**

Chronicle automatically attaches AI conversation transcripts to every commit Claude Code makes, using [git notes](https://git-scm.com/docs/git-notes) and/or a rolling log file. When you run `git blame` six months from now and wonder "what was the reasoning behind this change?", the conversation is right there on the commit.

```
$ git notes show a3f21bc

── chronicle ── a3f21bc ──────────────────────────────────
commit:  feat: add JWT refresh token rotation
session: 8f2a9c01…
author:  yourname
date:    2026-03-26T14:32:01Z
──────────────────────────────────────────────────────────

👤 The refresh tokens are expiring too fast. Can you add rotation
   so users don't get logged out mid-session?

🤖 Let me look at the auth module...
   [Read src/auth/tokens.ts]
   The issue is that refresh tokens have a fixed 15-minute TTL with
   no rotation. I'll implement sliding-window rotation.

👤 What about token replay attacks?

🤖 Good catch. I'll add a token family ID so if a stolen token
   is replayed after rotation, the entire family gets invalidated.
   [Edit src/auth/tokens.ts]
   [$ npm test]

── end chronicle ─────────────────────────────────────────
```

## Install

```
/plugin marketplace add thenewguardai/tng-toolbox
/plugin install chronicle@tng-toolbox
```

That's it. Chronicle activates automatically on every `git commit` Claude Code makes.

## How It Works

1. A `PostToolUse` hook detects when Claude runs `git commit`
2. Finds the current session transcript (`~/.claude/projects/…/*.jsonl`)
3. Extracts only the conversation **since the previous commit** — no redundant context
4. Formats prompts and responses into a readable log (tool calls summarized compactly)
5. Depending on `CHRONICLE_MODE`:
   - **notes** (default): attaches it to the new commit via `git notes add`
   - **log**: appends it to `.chronicle/log.md` in your repo
   - **both**: does both

Notes live in `refs/notes/commits` and don't clutter your commit messages or log. The log file lives in `.chronicle/log.md` and can be committed as a repo asset.

## Commands

| Command | Description |
|---|---|
| `/chronicle:show [sha]` | Show the conversation for a commit (default: HEAD) |
| `/chronicle:search <query>` | Search conversations across your git history |
| `/chronicle:stats` | Coverage stats — which commits have notes attached |

## Push Notes to Remote

Git notes don't push by default. One-time setup per repo:

```bash
git config --add remote.origin.push "+refs/notes/commits:refs/notes/commits"
git config --add remote.origin.fetch "+refs/notes/commits:refs/notes/commits"
```

Now notes travel with `git push` and `git pull`.

## Rolling Log File

Set `CHRONICLE_MODE=log` or `CHRONICLE_MODE=both` to write conversations to `.chronicle/log.md`. Each commit appends a new section:

```markdown
## a3f21bc — feat: add JWT refresh (2026-03-26T14:32:01Z)

> session: 8f2a9c01… · author: yourname

👤 The refresh tokens are expiring too fast...
🤖 Let me look at the auth module...

---
```

The log file is tracked by git (not gitignored), so you can commit it as a repo asset whenever you choose. Add `.chronicle/` to your `.gitignore` if you prefer to keep it local.

## Configuration

Create a `.chroniclerc` file in your repo root:

```ini
# Output mode: notes, log, or both (default: notes)
CHRONICLE_MODE=notes

# Also store the raw JSONL transcript as a separate git note (default: false)
# WARNING: This stores the entire session JSONL in a git note, which can be
# very large (multi-MB) for long sessions. This will increase your repo size
# significantly over time. Use for debugging or deep inspection only.
CHRONICLE_FULL=false

# Max readable summary size in KB (default: 20)
CHRONICLE_MAX_SUMMARY_KB=20

# Disable chronicle for this repo (default: true)
CHRONICLE_ENABLED=true
```

Or set these as environment variables.

## Design Decisions

**Why git notes, not commit messages?** Commit messages should be concise. Notes are supplementary metadata — optional to fetch, and they can be amended without rewriting history.

**Why PostToolUse, not a git hook?** A traditional `post-commit` hook doesn't know about the Claude Code session. This hook receives `session_id` on stdin, which is the key to finding the transcript.

**Why scope to "since last commit"?** A session might span 10 commits. The full transcript on each one would be redundant. You get just the conversation that led to *this specific* commit.

**What about private conversations?** Notes don't push by default — you opt in per repo. The log file is tracked by git but not committed automatically — you choose when to `git add .chronicle/`. For public repos, review your notes and logs before pushing.

## Requirements

- Claude Code v2.x+
- Python 3.8+ (for the transcript formatter)
- `jq` (for parsing hook input)
- Git 2.40+

## License

MIT — [The New Guard AI](https://thenewguard.ai)
