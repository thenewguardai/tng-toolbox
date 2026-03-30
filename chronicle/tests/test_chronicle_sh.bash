#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# Integration tests for chronicle.sh
#
# These tests verify the gating logic, config loading, and end-to-end
# note attachment in a temporary git repo. Requires: git, jq, python3.
# ─────────────────────────────────────────────────────────────────
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHRONICLE_SH="$SCRIPT_DIR/../scripts/chronicle.sh"
PASS=0
FAIL=0
ERRORS=""

# ── Helpers ─────────────────────────────────────────────────────

setup_repo() {
  local tmpdir
  tmpdir=$(mktemp -d)
  git -C "$tmpdir" init -q
  git -C "$tmpdir" config user.name "Test User"
  git -C "$tmpdir" config user.email "test@test.com"
  echo "$tmpdir"
}

cleanup() {
  [ -n "${TEST_REPO:-}" ] && rm -rf "$TEST_REPO" || true
  [ -n "${FAKE_CLAUDE_DIR:-}" ] && rm -rf "$FAKE_CLAUDE_DIR" || true
}

make_hook_input() {
  local cmd="${1:-git commit -m test}"
  local session_id="${2:-abc12345}"
  local cwd="${3:-$TEST_REPO}"
  printf '{"tool_input":{"command":"%s"},"session_id":"%s","cwd":"%s"}' \
    "$cmd" "$session_id" "$cwd"
}

make_session_file() {
  local session_id="$1"
  local project_slug
  project_slug=$(echo "$TEST_REPO" | sed 's|^/||; s|/|-|g')
  local project_dir="$FAKE_CLAUDE_DIR/$project_slug"
  mkdir -p "$project_dir"
  local session_file="$project_dir/${session_id}-session.jsonl"

  local ts
  ts=$(date +%s)
  echo '{"role":"user","content":"Fix the auth bug","timestamp":'"$ts"'}' > "$session_file"
  echo '{"role":"assistant","content":"Looking into it now","timestamp":'"$ts"'}' >> "$session_file"
  echo "$session_file"
}

assert_eq() {
  local desc="$1" expected="$2" actual="$3"
  if [ "$expected" = "$actual" ]; then
    PASS=$((PASS + 1))
    echo "  ✓ $desc"
  else
    FAIL=$((FAIL + 1))
    ERRORS="${ERRORS}\n  ✗ $desc: expected '$expected', got '$actual'"
    echo "  ✗ $desc"
  fi
}

assert_contains() {
  local desc="$1" haystack="$2" needle="$3"
  if echo "$haystack" | grep -q "$needle"; then
    PASS=$((PASS + 1))
    echo "  ✓ $desc"
  else
    FAIL=$((FAIL + 1))
    ERRORS="${ERRORS}\n  ✗ $desc: '$needle' not found in output"
    echo "  ✗ $desc"
  fi
}

assert_not_contains() {
  local desc="$1" haystack="$2" needle="$3"
  if ! echo "$haystack" | grep -q "$needle"; then
    PASS=$((PASS + 1))
    echo "  ✓ $desc"
  else
    FAIL=$((FAIL + 1))
    ERRORS="${ERRORS}\n  ✗ $desc: '$needle' should not appear in output"
    echo "  ✗ $desc"
  fi
}

assert_file_exists() {
  local desc="$1" path="$2"
  if [ -f "$path" ]; then
    PASS=$((PASS + 1))
    echo "  ✓ $desc"
  else
    FAIL=$((FAIL + 1))
    ERRORS="${ERRORS}\n  ✗ $desc: file '$path' does not exist"
    echo "  ✗ $desc"
  fi
}

# ── Tests ───────────────────────────────────────────────────────

test_gate_non_commit() {
  echo "test: gates on non-commit commands"
  TEST_REPO=$(setup_repo)
  trap cleanup EXIT

  local exit_code=0
  make_hook_input "ls -la" | bash "$CHRONICLE_SH" 2>/dev/null || exit_code=$?
  assert_eq "exits 0 for non-commit" "0" "$exit_code"

  cleanup
}

test_gate_disabled() {
  echo "test: respects CHRONICLE_ENABLED=false"
  TEST_REPO=$(setup_repo)
  FAKE_CLAUDE_DIR=$(mktemp -d)
  trap cleanup EXIT

  mkdir -p "$TEST_REPO/.chronicle"
  echo "CHRONICLE_ENABLED=false" > "$TEST_REPO/.chronicle/config"

  # Make a real commit so HEAD exists
  echo "x" > "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add file.txt
  git -C "$TEST_REPO" commit -q -m "init"

  local exit_code=0
  HOME_BAK="$HOME"
  export HOME="$(dirname "$FAKE_CLAUDE_DIR")"
  make_hook_input "git commit -m test" "abc12345" "$TEST_REPO" \
    | bash "$CHRONICLE_SH" 2>/dev/null || exit_code=$?
  export HOME="$HOME_BAK"

  assert_eq "exits 0 when disabled" "0" "$exit_code"

  # Verify no note was attached
  local note
  note=$(git -C "$TEST_REPO" notes --ref=refs/notes/commits show HEAD 2>/dev/null || echo "none")
  assert_eq "no note attached when disabled" "none" "$note"

  cleanup
}

test_gate_invalid_mode() {
  echo "test: rejects invalid CHRONICLE_MODE"
  TEST_REPO=$(setup_repo)
  FAKE_CLAUDE_DIR=$(mktemp -d)
  trap cleanup EXIT

  mkdir -p "$TEST_REPO/.chronicle"
  echo "CHRONICLE_MODE=invalid" > "$TEST_REPO/.chronicle/config"

  echo "x" > "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add file.txt
  git -C "$TEST_REPO" commit -q -m "init"

  local output
  HOME_BAK="$HOME"
  export HOME="$(dirname "$FAKE_CLAUDE_DIR")"
  output=$(make_hook_input "git commit -m test" "abc12345" "$TEST_REPO" \
    | bash "$CHRONICLE_SH" 2>&1 || true)
  export HOME="$HOME_BAK"

  assert_contains "reports invalid mode" "$output" "invalid CHRONICLE_MODE"

  cleanup
}

test_note_attachment() {
  echo "test: attaches note to commit (mode=notes)"
  TEST_REPO=$(setup_repo)
  FAKE_CLAUDE_DIR=$(mktemp -d)
  trap cleanup EXIT

  # Create initial commit
  echo "initial" > "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add file.txt
  git -C "$TEST_REPO" commit -q -m "initial commit"

  # Create session file
  local session_id="sess1234"
  HOME_BAK="$HOME"
  export HOME="$(dirname "$FAKE_CLAUDE_DIR")"
  mkdir -p "$HOME/.claude/projects"
  FAKE_CLAUDE_DIR="$HOME/.claude/projects"
  make_session_file "$session_id"

  # Make the commit that chronicle should annotate
  echo "change" >> "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add file.txt
  git -C "$TEST_REPO" commit -q -m "feat: add feature"

  # Run chronicle
  local output
  output=$(make_hook_input "git commit -m 'feat: add feature'" "$session_id" "$TEST_REPO" \
    | bash "$CHRONICLE_SH" 2>&1)
  export HOME="$HOME_BAK"

  assert_contains "reports success" "$output" "chronicle: attached conversation"

  local note
  note=$(git -C "$TEST_REPO" notes --ref=refs/notes/commits show HEAD 2>/dev/null || echo "")
  assert_contains "note has chronicle header" "$note" "── chronicle ──"
  assert_contains "note has commit subject" "$note" "feat: add feature"
  assert_contains "note has conversation" "$note" "Fix the auth bug"

  cleanup
}

test_log_mode() {
  echo "test: appends to log file (mode=log)"
  TEST_REPO=$(setup_repo)
  FAKE_CLAUDE_DIR=$(mktemp -d)
  trap cleanup EXIT

  mkdir -p "$TEST_REPO/.chronicle"
  echo "CHRONICLE_MODE=log" > "$TEST_REPO/.chronicle/config"

  echo "initial" > "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add .chronicle file.txt
  git -C "$TEST_REPO" commit -q -m "initial commit"

  local session_id="sess5678"
  HOME_BAK="$HOME"
  export HOME="$(dirname "$FAKE_CLAUDE_DIR")"
  mkdir -p "$HOME/.claude/projects"
  FAKE_CLAUDE_DIR="$HOME/.claude/projects"
  make_session_file "$session_id"

  echo "change" >> "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add file.txt
  git -C "$TEST_REPO" commit -q -m "feat: log test"

  local output
  output=$(make_hook_input "git commit -m 'feat: log test'" "$session_id" "$TEST_REPO" \
    | bash "$CHRONICLE_SH" 2>&1)
  export HOME="$HOME_BAK"

  assert_contains "reports log success" "$output" "chronicle: logged conversation"

  # Find the session log file (per-session naming)
  local log_file
  log_file=$(find "$TEST_REPO/.chronicle/log" -name "*_sess56*.md" -type f 2>/dev/null | head -1)
  assert_file_exists "session log file created" "$log_file"

  local log_content
  log_content=$(cat "$log_file")
  assert_contains "log has session header" "$log_content" "# Chronicle"
  assert_contains "log has commit subject" "$log_content" "feat: log test"
  assert_contains "log has conversation" "$log_content" "Fix the auth bug"

  # Verify no git note was attached in log-only mode
  local note
  note=$(git -C "$TEST_REPO" notes --ref=refs/notes/commits show HEAD 2>/dev/null || echo "none")
  assert_eq "no note in log mode" "none" "$note"

  cleanup
}

test_both_mode() {
  echo "test: attaches note AND appends log (mode=both)"
  TEST_REPO=$(setup_repo)
  FAKE_CLAUDE_DIR=$(mktemp -d)
  trap cleanup EXIT

  mkdir -p "$TEST_REPO/.chronicle"
  echo "CHRONICLE_MODE=both" > "$TEST_REPO/.chronicle/config"

  echo "initial" > "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add .chronicle file.txt
  git -C "$TEST_REPO" commit -q -m "initial commit"

  local session_id="sess9999"
  HOME_BAK="$HOME"
  export HOME="$(dirname "$FAKE_CLAUDE_DIR")"
  mkdir -p "$HOME/.claude/projects"
  FAKE_CLAUDE_DIR="$HOME/.claude/projects"
  make_session_file "$session_id"

  echo "change" >> "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add file.txt
  git -C "$TEST_REPO" commit -q -m "feat: both test"

  local output
  output=$(make_hook_input "git commit -m 'feat: both test'" "$session_id" "$TEST_REPO" \
    | bash "$CHRONICLE_SH" 2>&1)
  export HOME="$HOME_BAK"

  assert_contains "reports both success" "$output" "chronicle: attached and logged"

  local note
  note=$(git -C "$TEST_REPO" notes --ref=refs/notes/commits show HEAD 2>/dev/null || echo "")
  assert_contains "note exists" "$note" "── chronicle ──"

  local log_file
  log_file=$(find "$TEST_REPO/.chronicle/log" -name "*_sess99*.md" -type f 2>/dev/null | head -1)
  assert_file_exists "session log file exists" "$log_file"

  cleanup
}

test_no_session_file() {
  echo "test: exits gracefully when no session transcript found"
  TEST_REPO=$(setup_repo)
  FAKE_CLAUDE_DIR=$(mktemp -d)
  trap cleanup EXIT

  echo "x" > "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add file.txt
  git -C "$TEST_REPO" commit -q -m "init"

  HOME_BAK="$HOME"
  export HOME="$(dirname "$FAKE_CLAUDE_DIR")"
  mkdir -p "$HOME/.claude/projects"

  local exit_code=0
  make_hook_input "git commit -m test" "nonexistent" "$TEST_REPO" \
    | bash "$CHRONICLE_SH" 2>/dev/null || exit_code=$?
  export HOME="$HOME_BAK"

  assert_eq "exits 0 with no session" "0" "$exit_code"

  cleanup
}

test_session_log_reuse() {
  echo "test: second commit in same session appends to existing log file"
  TEST_REPO=$(setup_repo)
  FAKE_CLAUDE_DIR=$(mktemp -d)
  trap cleanup EXIT

  mkdir -p "$TEST_REPO/.chronicle"
  echo "CHRONICLE_MODE=log" > "$TEST_REPO/.chronicle/config"

  echo "initial" > "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add .chronicle file.txt
  git -C "$TEST_REPO" commit -q -m "initial commit"

  local session_id="sessAAAA"
  HOME_BAK="$HOME"
  export HOME="$(dirname "$FAKE_CLAUDE_DIR")"
  mkdir -p "$HOME/.claude/projects"
  FAKE_CLAUDE_DIR="$HOME/.claude/projects"
  make_session_file "$session_id"

  # First commit
  echo "change1" >> "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add file.txt
  git -C "$TEST_REPO" commit -q -m "feat: first feature"

  make_hook_input "git commit -m 'feat: first feature'" "$session_id" "$TEST_REPO" \
    | bash "$CHRONICLE_SH" 2>/dev/null

  local file_count
  file_count=$(find "$TEST_REPO/.chronicle/log" -name "*.md" -type f 2>/dev/null | wc -l)
  assert_eq "one log file after first commit" "1" "$file_count"

  # Second commit, same session, different subject
  echo "change2" >> "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add file.txt
  git -C "$TEST_REPO" commit -q -m "fix: second fix"

  make_hook_input "git commit -m 'fix: second fix'" "$session_id" "$TEST_REPO" \
    | bash "$CHRONICLE_SH" 2>/dev/null
  export HOME="$HOME_BAK"

  file_count=$(find "$TEST_REPO/.chronicle/log" -name "*.md" -type f 2>/dev/null | wc -l)
  assert_eq "still one log file after second commit" "1" "$file_count"

  local log_file
  log_file=$(find "$TEST_REPO/.chronicle/log" -name "*_sessAAAA*.md" -type f | head -1)
  local log_content
  log_content=$(cat "$log_file")
  assert_contains "log has first commit" "$log_content" "feat: first feature"
  assert_contains "log has second commit" "$log_content" "fix: second fix"

  cleanup
}

test_log_topic_sanitization() {
  echo "test: log filename sanitizes special characters in commit subject"
  TEST_REPO=$(setup_repo)
  FAKE_CLAUDE_DIR=$(mktemp -d)
  trap cleanup EXIT

  mkdir -p "$TEST_REPO/.chronicle"
  echo "CHRONICLE_MODE=log" > "$TEST_REPO/.chronicle/config"

  echo "initial" > "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add .chronicle file.txt
  git -C "$TEST_REPO" commit -q -m "initial commit"

  local session_id="sessBBBB"
  HOME_BAK="$HOME"
  export HOME="$(dirname "$FAKE_CLAUDE_DIR")"
  mkdir -p "$HOME/.claude/projects"
  FAKE_CLAUDE_DIR="$HOME/.claude/projects"
  make_session_file "$session_id"

  echo "change" >> "$TEST_REPO/file.txt"
  git -C "$TEST_REPO" add file.txt
  git -C "$TEST_REPO" commit -q -m "feat(auth): fix OAuth2.0 / PKCE flow!!!"

  make_hook_input "git commit -m 'feat(auth): fix OAuth2.0 / PKCE flow!!!'" "$session_id" "$TEST_REPO" \
    | bash "$CHRONICLE_SH" 2>/dev/null
  export HOME="$HOME_BAK"

  local log_file
  log_file=$(find "$TEST_REPO/.chronicle/log" -name "*_sessBBBB*.md" -type f | head -1)
  assert_file_exists "log file created with sanitized name" "$log_file"

  # Filename should not contain special chars
  local filename
  filename=$(basename "$log_file")
  assert_not_contains "no parens in filename" "$filename" "("
  assert_not_contains "no slashes in filename" "$filename" "/"
  assert_not_contains "no bangs in filename" "$filename" "!"

  cleanup
}

# ── Run ─────────────────────────────────────────────────────────

echo "=== chronicle.sh integration tests ==="
echo ""

test_gate_non_commit
echo ""
test_gate_disabled
echo ""
test_gate_invalid_mode
echo ""
test_no_session_file
echo ""
test_note_attachment
echo ""
test_log_mode
echo ""
test_both_mode
echo ""
test_session_log_reuse
echo ""
test_log_topic_sanitization

echo ""
echo "=== Results: $PASS passed, $FAIL failed ==="

if [ "$FAIL" -gt 0 ]; then
  echo ""
  echo "Failures:"
  echo -e "$ERRORS"
  exit 1
fi
