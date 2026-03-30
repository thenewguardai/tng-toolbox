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

👤 14:22 (+0:00)  The refresh tokens are expiring too fast. Can you
   add rotation so users don't get logged out mid-session?

🤖 14:23 (+0:45)  Let me look at the auth module...
   [Read src/auth/tokens.ts] → 142 lines
   The issue is that refresh tokens have a fixed 15-minute TTL with
   no rotation. I'll implement sliding-window rotation.

👤 14:28 (+5:32)  What about token replay attacks?

🤖 14:28 (+5:40)  Good catch. I'll add a token family ID so if a
   stolen token is replayed after rotation, the entire family gets
   invalidated.
   [Edit src/auth/tokens.ts]
   [$ npm test] → Tests: 24 passed, 0 failed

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
4. Looks back to include the **triggering human prompt**, even if it predates the commit window
5. Formats prompts and responses with per-message timestamps (`HH:MM (+elapsed)`)
6. Summarizes tool calls with one-line output excerpts (e.g., `[$ npm test] → Tests passed`)
7. **Redacts detected secrets** before writing (API keys, connection strings, tokens)
8. Depending on `CHRONICLE_MODE`:
   - **notes** (default): attaches it to the new commit via `git notes add`
   - **log**: appends it to a per-session file in `.chronicle/log/`
   - **both**: does both

Notes live in `refs/notes/commits` and don't clutter your commit messages or log. Log files live in `.chronicle/log/` as per-session markdown files that can be committed as repo assets.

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

## Rolling Log Files

Set `CHRONICLE_MODE=log` or `CHRONICLE_MODE=both` to write conversations to `.chronicle/log/`. Each Claude Code session gets its own file:

```
.chronicle/log/
├── 2026-03-29_chronicle-plugin_44638e87.md
├── 2026-03-30_fix-auth-bug_a1b2c3d4.md
└── 2026-03-30_add-tests_e5f6g7h8.md
```

Filenames are `YYYY-MM-DD_topic_sessionid.md` — sortable by date, scannable by topic. If a session spans multiple commits, they all append to the same file:

```markdown
# Chronicle — session 44638e87…

## a3f21bc — feat: add JWT refresh (2026-03-26T14:32:01Z)

> author: yourname

👤 14:22 (+0:00)  The refresh tokens are expiring too fast...
🤖 14:23 (+0:45)  Let me look at the auth module...
   [Read src/auth/tokens.ts] → 142 lines

---

## 7c1e3d0 — fix: token replay (2026-03-26T14:50:00Z)

> author: yourname

👤 14:45 (+0:00)  What about replay attacks?
🤖 14:45 (+0:12)  I'll add a token family ID...

---
```

Log files are tracked by git (not gitignored), so you can commit them whenever you choose. Add `.chronicle/` to your `.gitignore` if you prefer to keep them local.

Search across all sessions with `grep -r "auth bug" .chronicle/log/`.

## Security & Redaction

Chronicle automatically redacts detected secrets before writing to notes or logs:

- **Sensitive file paths**: reads of `.env`, `.pem`, `.key`, `id_rsa`, `credentials.json`, etc. have their content excerpts replaced with `[contents redacted]`
- **API keys & tokens**: patterns like `sk-...`, `ghp_...`, `AKIA...`, `xox...`, `eyJ...` (JWT) are replaced with `[REDACTED]`
- **Connection strings**: `postgres://user:pass@host` and similar database URLs are redacted
- **Secret assignments**: `PASSWORD=...`, `SECRET_KEY=...`, `API_KEY=...` in command output are redacted

**Limitations — review before pushing:**
- Secrets without recognized prefixes (e.g., a plain password `myP@ss`) are not caught
- If Claude discusses a secret in prose without using a known assignment pattern, it may pass through
- `CHRONICLE_FULL=true` stores raw session JSONL with **no redaction** — treat it as sensitive

For public repos, always review `git notes show` and `.chronicle/log/` before pushing.

## Configuration

Create a `.chronicle/config` file in your repo root:

```ini
# Output mode: notes, log, or both (default: notes)
CHRONICLE_MODE=notes

# Also store the raw JSONL transcript as a separate git note (default: false)
# WARNING: This stores the ENTIRE unredacted session JSONL in a git note,
# which can be very large (multi-MB) and may contain sensitive data.
# Use for debugging or short-lived inspection only.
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
