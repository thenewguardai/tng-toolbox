#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# chronicle.sh — Attach AI conversations to git commits as notes
# Part of tng-toolbox (https://github.com/thenewguardai/tng-toolbox)
#
# Runs as a Claude Code PostToolUse hook on Bash commands.
# Detects git commit, finds the session transcript, extracts only
# the conversation since the previous commit, and attaches it as
# a git note and/or appends to a rolling log file.
# ─────────────────────────────────────────────────────────────────
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ── Config (override via env or .chronicle/config file) ─────────
CHRONICLE_FULL="${CHRONICLE_FULL:-false}"
CHRONICLE_MAX_SUMMARY_KB="${CHRONICLE_MAX_SUMMARY_KB:-20}"
CHRONICLE_NOTES_REF="${CHRONICLE_NOTES_REF:-refs/notes/commits}"
CHRONICLE_FULL_REF="${CHRONICLE_FULL_REF:-refs/notes/chronicle-full}"
CHRONICLE_ENABLED="${CHRONICLE_ENABLED:-true}"
CHRONICLE_MODE="${CHRONICLE_MODE:-notes}"  # notes, log, or both

# ── Read hook input from stdin ──────────────────────────────────
HOOK_DATA=$(cat)
COMMAND=$(echo "$HOOK_DATA" | jq -r '.tool_input.command // empty')
SESSION_ID=$(echo "$HOOK_DATA" | jq -r '.session_id // empty')
CWD=$(echo "$HOOK_DATA" | jq -r '.cwd // empty')

# ── Gate: only activate on git commit ───────────────────────────
if ! echo "$COMMAND" | grep -qE '^\s*git\s+commit'; then
  exit 0
fi

# ── Gate: check if enabled ──────────────────────────────────────
if [ -n "$CWD" ] && [ -f "$CWD/.chronicle/config" ]; then
  # shellcheck source=/dev/null
  source "$CWD/.chronicle/config"
elif [ -n "$CWD" ] && [ -f "$CWD/.chroniclerc" ]; then
  # Legacy location — still supported
  # shellcheck source=/dev/null
  source "$CWD/.chroniclerc"
fi

if [ "$CHRONICLE_ENABLED" != "true" ]; then
  exit 0
fi

# ── Validate mode ───────────────────────────────────────────────
case "$CHRONICLE_MODE" in
  notes|log|both) ;;
  *)
    echo "chronicle: invalid CHRONICLE_MODE '$CHRONICLE_MODE' (expected: notes, log, or both)" >&2
    exit 0
    ;;
esac

# ── Find the session transcript ─────────────────────────────────
CLAUDE_DIR="$HOME/.claude/projects"
SESSION_FILE=""

if [ -n "$SESSION_ID" ]; then
  SESSION_FILE=$(find "$CLAUDE_DIR" -name "${SESSION_ID}*.jsonl" -type f 2>/dev/null | head -1)
fi

if [ -z "$SESSION_FILE" ] && [ -n "$CWD" ]; then
  # Derive project slug from cwd (Claude Code uses path-with-dashes as dir names)
  PROJECT_SLUG=$(echo "$CWD" | sed 's|/|-|g')
  PROJECT_DIR="$CLAUDE_DIR/$PROJECT_SLUG"

  if [ -d "$PROJECT_DIR" ]; then
    SESSION_FILE=$(find "$PROJECT_DIR" -name "*.jsonl" -type f -printf '%T@ %p\n' 2>/dev/null \
      | sort -rn | head -1 | cut -d' ' -f2-)
  fi

  # Last resort: find recent JSONL, but only if its path contains our project slug
  if [ -z "$SESSION_FILE" ] && [ -d "$CWD/.git" ]; then
    CANDIDATE=$(find "$CLAUDE_DIR" -name "*.jsonl" -type f -newer "$CWD/.git/HEAD" -printf '%T@ %p\n' 2>/dev/null \
      | sort -rn | head -1 | cut -d' ' -f2-)
    if [ -n "$CANDIDATE" ] && echo "$CANDIDATE" | grep -q "$PROJECT_SLUG"; then
      SESSION_FILE="$CANDIDATE"
    fi
  fi
fi

if [ -z "$SESSION_FILE" ] || [ ! -f "$SESSION_FILE" ]; then
  # No transcript found — might be a manual git commit, not Claude's
  exit 0
fi

# ── Determine the new commit SHA ────────────────────────────────
# PostToolUse fires after the tool completes, so HEAD should already
# point to the new commit. Retry once for rare filesystem-lag cases.
COMMIT_SHA=$(git -C "$CWD" rev-parse HEAD 2>/dev/null) || {
  sleep 0.1
  COMMIT_SHA=$(git -C "$CWD" rev-parse HEAD 2>/dev/null) || {
    echo "chronicle: could not resolve HEAD" >&2
    exit 0
  }
}

# ── Determine the previous commit timestamp ─────────────────────
# Used to scope the transcript to "since last commit".
# HEAD~1 legitimately fails on the first commit — || true is intentional.
PREV_COMMIT_TIME=""
PARENT_SHA=$(git -C "$CWD" rev-parse HEAD~1 2>/dev/null) || true

if [ -n "$PARENT_SHA" ]; then
  PREV_COMMIT_TIME=$(git -C "$CWD" log -1 --format='%ct' "$PARENT_SHA" 2>/dev/null) || true
fi

# ── Format the conversation ─────────────────────────────────────
SUMMARY=$(python3 "$SCRIPT_DIR/format-transcript.py" \
  --max-kb "$CHRONICLE_MAX_SUMMARY_KB" \
  --since "${PREV_COMMIT_TIME:-0}" \
  < "$SESSION_FILE")

if [ -z "$SUMMARY" ] || [ "$SUMMARY" = "empty" ]; then
  exit 0
fi

# ── Build metadata ──────────────────────────────────────────────
TIMESTAMP=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
GIT_USER=$(git -C "$CWD" config user.name 2>/dev/null || echo "unknown")
COMMIT_SUBJECT=$(git -C "$CWD" log -1 --format='%s' HEAD 2>/dev/null || echo "")
SHORT_SHA="${COMMIT_SHA:0:7}"
SHORT_SESSION="${SESSION_ID:0:8}"

# ── Attach git note ─────────────────────────────────────────────
if [[ "$CHRONICLE_MODE" == "notes" || "$CHRONICLE_MODE" == "both" ]]; then
  NOTE="── chronicle ── ${SHORT_SHA} ──────────────────────────────────
commit:  ${COMMIT_SUBJECT}
session: ${SHORT_SESSION}…
author:  ${GIT_USER}
date:    ${TIMESTAMP}
──────────────────────────────────────────────────────────────────

${SUMMARY}

── end chronicle ─────────────────────────────────────────────────"

  git -C "$CWD" notes --ref="$CHRONICLE_NOTES_REF" add -f -m "$NOTE" "$COMMIT_SHA" 2>/dev/null || {
    echo "chronicle: failed to attach note to $SHORT_SHA" >&2
  }

  # Full transcript (optional).
  # WARNING: can produce very large git notes for long sessions.
  if [ "$CHRONICLE_FULL" = "true" ]; then
    git -C "$CWD" notes --ref="$CHRONICLE_FULL_REF" add -f \
      -m "$(cat "$SESSION_FILE")" "$COMMIT_SHA" 2>/dev/null || true
  fi
fi

# ── Append to session log file ──────────────────────────────────
if [[ "$CHRONICLE_MODE" == "log" || "$CHRONICLE_MODE" == "both" ]]; then
  LOG_DIR="$CWD/.chronicle/log"
  mkdir -p "$LOG_DIR"

  # Filename: YYYY-MM-DD_topic_sessionid.md
  # Topic is derived from the first commit subject in this session's log,
  # or the current commit subject if this is the first entry.
  DATE_PREFIX=$(echo "$TIMESTAMP" | cut -d'T' -f1)
  TOPIC=$(echo "$COMMIT_SUBJECT" | sed 's/[^a-zA-Z0-9]/-/g; s/--*/-/g; s/^-//; s/-$//' | cut -c1-50 | tr '[:upper:]' '[:lower:]')
  SESSION_LOG_FILE="$LOG_DIR/${DATE_PREFIX}_${TOPIC}_${SHORT_SESSION}.md"

  # Check if a log file for this session already exists (topic may differ across commits)
  EXISTING=$(find "$LOG_DIR" -maxdepth 1 -name "*_${SHORT_SESSION}.md" -type f 2>/dev/null | head -1)
  if [ -n "$EXISTING" ]; then
    SESSION_LOG_FILE="$EXISTING"
  fi

  if [ ! -f "$SESSION_LOG_FILE" ]; then
    printf "# Chronicle — session %s…\n\n" "$SHORT_SESSION" > "$SESSION_LOG_FILE"
  fi

  cat >> "$SESSION_LOG_FILE" <<ENTRY
## ${SHORT_SHA} — ${COMMIT_SUBJECT} (${TIMESTAMP})

> author: ${GIT_USER}

${SUMMARY}

---

ENTRY
fi

# ── Report ──────────────────────────────────────────────────────
case "$CHRONICLE_MODE" in
  notes) echo "chronicle: attached conversation to ${SHORT_SHA}" >&2 ;;
  log)   echo "chronicle: logged conversation for ${SHORT_SHA}" >&2 ;;
  both)  echo "chronicle: attached and logged conversation for ${SHORT_SHA}" >&2 ;;
esac

exit 0
