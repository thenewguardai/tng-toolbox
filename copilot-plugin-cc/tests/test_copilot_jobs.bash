#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# Integration tests for the copilot plugin scripts.
# Uses a mock copilot binary in PATH (tests/mocks/copilot).
# ─────────────────────────────────────────────────────────────────
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPANION="$PLUGIN_ROOT/scripts/copilot-companion.sh"
HOOK_STOP="$PLUGIN_ROOT/scripts/stop-review-gate-hook.sh"
HOOK_CLEANUP="$PLUGIN_ROOT/scripts/session-cleanup-hook.sh"
MOCK_DIR="$SCRIPT_DIR/mocks"

PASS=0
FAIL=0
ERRORS=""

chmod +x "$MOCK_DIR/copilot"
export PATH="$MOCK_DIR:$PATH"
export CLAUDE_PLUGIN_ROOT="$PLUGIN_ROOT"

TMPROOT="$(mktemp -d)"
export COPILOT_PLUGIN_LOGDIR="$TMPROOT"
trap 'rm -rf "$TMPROOT"' EXIT

ok()   { PASS=$((PASS + 1)); echo "  ✓ $1"; }
fail() { FAIL=$((FAIL + 1)); ERRORS="${ERRORS}\n  ✗ $1"; echo "  ✗ $1"; }

assert_eq() {
  if [[ "$2" == "$3" ]]; then ok "$1"; else fail "$1: expected '$2', got '$3'"; fi
}
assert_contains() {
  if echo "$2" | grep -qF -- "$3"; then ok "$1"; else fail "$1: '$3' not in output"; fi
}
assert_file_contains() {
  if [[ -f "$2" ]] && grep -qF -- "$3" "$2"; then ok "$1"; else fail "$1: '$3' not in $2"; fi
}

wait_until() {
  local check="$1" timeout="${2:-5}" elapsed=0
  while ! eval "$check"; do
    sleep 0.2
    elapsed=$(awk "BEGIN{print $elapsed+0.2}")
    if (( $(echo "$elapsed >= $timeout" | bc -l) )); then return 1; fi
  done
}

reset_jobs_dir() {
  rm -rf "$TMPROOT"
  mkdir -p "$TMPROOT"
}

# ─── Tests: companion dispatcher ────────────────────────────────

test_dispatcher_unknown_subcommand() {
  echo "▶ companion: unknown subcommand"
  set +e
  output="$(bash "$COMPANION" frobnicate 2>&1)"
  rc=$?
  set -e
  assert_eq "exits 2" "2" "$rc"
  assert_contains "error mentions usage" "$output" "Unknown subcommand"
}

test_dispatcher_no_args() {
  echo "▶ companion: no args prints usage"
  set +e
  output="$(bash "$COMPANION" 2>&1)"
  rc=$?
  set -e
  assert_eq "exits 2" "2" "$rc"
  assert_contains "shows usage" "$output" "Usage:"
}

# ─── Tests: setup ────────────────────────────────────────────────

test_setup_runs() {
  echo "▶ setup runs and reports"
  unset MOCK_DELAY MOCK_EXIT
  export GH_TOKEN="ghp_fake_for_test"
  export MOCK_VERSION="copilot/9.9.9-test"
  set +e
  output="$(bash "$COMPANION" setup 2>&1)"
  set -e
  assert_contains "binary path reported" "$output" "copilot binary:"
  assert_contains "auth reported" "$output" "\$GH_TOKEN is set"
  assert_contains "version reported" "$output" "9.9.9-test"
  unset GH_TOKEN MOCK_VERSION
}

# ─── Tests: review (sync) ───────────────────────────────────────

test_review_uses_prompt_template() {
  echo "▶ review: prompt template substitutes BASE and FOCUS"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT
  export MOCK_OUTPUT="review run"
  output="$(bash "$COMPANION" review --base develop "auth flow" 2>&1)"
  assert_contains "BASE substituted" "$output" "between develop and HEAD"
  assert_contains "FOCUS substituted" "$output" "auth flow"
  assert_contains "stdout from mock" "$output" "review run"
}

test_review_strips_exec_flags() {
  echo "▶ review: --wait/--background do not appear in prompt"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT
  output="$(bash "$COMPANION" review --wait --background "test focus" 2>&1)"
  if echo "$output" | grep -E '^PROMPT=.*--wait' >/dev/null; then
    fail "--wait leaked into prompt"
  else
    ok "--wait does not leak into prompt"
  fi
  if echo "$output" | grep -E '^PROMPT=.*--background' >/dev/null; then
    fail "--background leaked into prompt"
  else
    ok "--background does not leak into prompt"
  fi
}

test_adversarial_review_uses_own_template() {
  echo "▶ adversarial-review: distinct prompt template"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT
  output="$(bash "$COMPANION" adversarial-review --base main "concurrency" 2>&1)"
  assert_contains "adversarial framing in prompt" "$output" "challenge the chosen approach"
  assert_contains "FOCUS substituted" "$output" "concurrency"
}

test_plan_uses_template() {
  echo "▶ plan: substitutes REQUEST"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT
  output="$(bash "$COMPANION" plan "add a feature flag for X" 2>&1)"
  assert_contains "request substituted" "$output" "add a feature flag for X"
  assert_contains "plan structure mentioned" "$output" "Step-by-step changes"
}

test_plan_requires_request() {
  echo "▶ plan: errors with no request"
  set +e
  output="$(bash "$COMPANION" plan 2>&1)"
  rc=$?
  set -e
  assert_eq "exits 2" "2" "$rc"
  assert_contains "tells user what's needed" "$output" "needs a description"
}

# ─── Tests: rescue (async) ──────────────────────────────────────

test_rescue_dispatch_creates_job() {
  echo "▶ rescue: default dispatch creates background job"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT
  export MOCK_OUTPUT="rescue ran"
  export MOCK_SHARE_OUTPUT="# Rescue transcript"
  output="$(bash "$COMPANION" rescue "do the thing")"
  assert_contains "JOB_ID printed" "$output" "JOB_ID=copilot-"
  assert_contains "follow-ups suggested" "$output" "/copilot:status"

  job_id="$(echo "$output" | grep -m1 '^JOB_ID=' | cut -d= -f2)"
  job_dir="$TMPROOT/jobs/$job_id"
  if ! wait_until "[[ -f '$job_dir/exit_code' ]]" 5; then
    fail "exit_code never written"; return
  fi
  assert_file_contains "task recorded in meta" "$job_dir/meta" "task=do the thing"
  assert_file_contains "log captures mock output" "$job_dir/log" "rescue ran"
  assert_file_contains "share transcript saved" "$job_dir/share.md" "Rescue transcript"
  assert_eq "exit code is 0" "0" "$(cat "$job_dir/exit_code")"
}

test_rescue_wait_streams_output() {
  echo "▶ rescue: --wait runs synchronously"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_SHARE_OUTPUT MOCK_EXIT
  export MOCK_OUTPUT="streamed inline"
  output="$(bash "$COMPANION" rescue --wait "quick task" 2>&1)"
  assert_contains "mock output streams back" "$output" "streamed inline"
  if echo "$output" | grep -q "^JOB_ID="; then
    fail "JOB_ID should not be printed in --wait mode"
  else
    ok "no JOB_ID in --wait mode"
  fi
  if [[ -d "$TMPROOT/jobs" ]] && [[ -n "$(ls -A "$TMPROOT/jobs" 2>/dev/null)" ]]; then
    fail "--wait should not create job dir"
  else
    ok "--wait does not create job dir"
  fi
}

test_rescue_task_alias() {
  echo "▶ rescue: 'task' subcommand still works (back-compat)"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_SHARE_OUTPUT
  export MOCK_OUTPUT="task alias"
  output="$(bash "$COMPANION" task "alias check")"
  assert_contains "task alias dispatches a job" "$output" "JOB_ID=copilot-"
}

test_rescue_no_task_errors() {
  echo "▶ rescue: errors with no task description"
  set +e
  output="$(bash "$COMPANION" rescue 2>&1)"
  rc=$?
  set -e
  assert_eq "exits 2" "2" "$rc"
  assert_contains "tells user what's needed" "$output" "needs a task description"
}

# ─── Tests: status / result / cancel / list / cleanup ───────────

test_status_done() {
  echo "▶ status: done"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue "task one")"
  job_id="$(echo "$output" | grep -m1 '^JOB_ID=' | cut -d= -f2)"
  job_dir="$TMPROOT/jobs/$job_id"
  wait_until "[[ -f '$job_dir/exit_code' ]]" 5 || true
  status_out="$(bash "$COMPANION" status "$job_id")"
  assert_contains "STATUS=done" "$status_out" "STATUS=done"
}

test_status_failed() {
  echo "▶ status: failed (N)"
  reset_jobs_dir
  export MOCK_EXIT=2
  unset MOCK_DELAY MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue "fails")"
  job_id="$(echo "$output" | grep -m1 '^JOB_ID=' | cut -d= -f2)"
  job_dir="$TMPROOT/jobs/$job_id"
  wait_until "[[ -f '$job_dir/exit_code' ]]" 5 || true
  unset MOCK_EXIT
  status_out="$(bash "$COMPANION" status "$job_id")"
  assert_contains "STATUS=failed (2)" "$status_out" "STATUS=failed (2)"
}

test_result_prefers_share() {
  echo "▶ result: prefers --share transcript"
  reset_jobs_dir
  export MOCK_SHARE_OUTPUT="# transcript-rendered"
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT
  output="$(bash "$COMPANION" rescue "share me")"
  job_id="$(echo "$output" | grep -m1 '^JOB_ID=' | cut -d= -f2)"
  job_dir="$TMPROOT/jobs/$job_id"
  wait_until "[[ -f '$job_dir/exit_code' ]]" 5 || true
  unset MOCK_SHARE_OUTPUT
  result_out="$(bash "$COMPANION" result "$job_id")"
  assert_contains "share transcript shown" "$result_out" "transcript-rendered"
}

test_result_default_is_latest() {
  echo "▶ result: no JOB_ID picks latest"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT
  export MOCK_OUTPUT="first job"
  bash "$COMPANION" rescue "first" >/dev/null
  sleep 1
  export MOCK_OUTPUT="second job"
  out2="$(bash "$COMPANION" rescue "second")"
  latest_id="$(echo "$out2" | grep -m1 '^JOB_ID=' | cut -d= -f2)"
  wait_until "[[ -f '$TMPROOT/jobs/$latest_id/exit_code' ]]" 5 || true
  result_out="$(bash "$COMPANION" result)"
  assert_contains "default is latest job ID" "$result_out" "$latest_id"
  assert_contains "result content matches second" "$result_out" "second job"
}

test_list_shows_jobs() {
  echo "▶ list: shows all jobs"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT
  bash "$COMPANION" rescue "alpha task" >/dev/null
  sleep 1
  bash "$COMPANION" rescue "beta task" >/dev/null
  sleep 1
  list_out="$(bash "$COMPANION" list)"
  assert_contains "shows alpha" "$list_out" "alpha task"
  assert_contains "shows beta" "$list_out" "beta task"
}

test_cancel_running_job() {
  echo "▶ cancel: terminates a running job"
  reset_jobs_dir
  export MOCK_DELAY=10
  unset MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue "long running")"
  job_id="$(echo "$output" | grep -m1 '^JOB_ID=' | cut -d= -f2)"
  job_dir="$TMPROOT/jobs/$job_id"

  status_pre="$(bash "$COMPANION" status "$job_id")"
  assert_contains "running before cancel" "$status_pre" "STATUS=running"

  cancel_out="$(bash "$COMPANION" cancel "$job_id")"
  assert_contains "cancel reports cancelled" "$cancel_out" "cancelled"

  wait_until "[[ -f '$job_dir/exit_code' ]]" 3 || true
  status_post="$(bash "$COMPANION" status "$job_id")"
  if echo "$status_post" | grep -q "STATUS=failed"; then
    ok "failed status after cancel"
  else
    fail "expected failed status, got: $(echo "$status_post" | grep '^STATUS=')"
  fi
  unset MOCK_DELAY
}

test_cancel_finished_is_noop() {
  echo "▶ cancel: already-finished is a no-op"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue "quick")"
  job_id="$(echo "$output" | grep -m1 '^JOB_ID=' | cut -d= -f2)"
  job_dir="$TMPROOT/jobs/$job_id"
  wait_until "[[ -f '$job_dir/exit_code' ]]" 5 || true
  cancel_out="$(bash "$COMPANION" cancel "$job_id")"
  assert_contains "reports already finished" "$cancel_out" "already finished"
}

test_cleanup_removes_old_jobs() {
  echo "▶ cleanup: removes old finished jobs, skips running ones"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT
  bash "$COMPANION" rescue "old job" >/dev/null
  old_id="$(ls "$TMPROOT/jobs" | head -1)"
  wait_until "[[ -f '$TMPROOT/jobs/$old_id/exit_code' ]]" 5 || true
  touch -d "30 days ago" "$TMPROOT/jobs/$old_id"
  bash "$COMPANION" rescue "fresh job" >/dev/null
  fresh_id="$(ls -t "$TMPROOT/jobs" | head -1)"
  wait_until "[[ -f '$TMPROOT/jobs/$fresh_id/exit_code' ]]" 5 || true

  cleanup_out="$(bash "$COMPANION" cleanup --days 14)"
  assert_contains "cleanup reports removed" "$cleanup_out" "removed 1"
  if [[ -d "$TMPROOT/jobs/$old_id" ]]; then
    fail "old job dir not removed"
  else
    ok "old job dir removed"
  fi
  if [[ -d "$TMPROOT/jobs/$fresh_id" ]]; then
    ok "fresh job dir preserved"
  else
    fail "fresh job dir was wrongly removed"
  fi
}

# ─── Tests: hooks ───────────────────────────────────────────────

test_stop_hook_skipped_when_disabled() {
  echo "▶ stop hook: no-op when COPILOT_STOP_REVIEW unset"
  reset_jobs_dir
  unset COPILOT_STOP_REVIEW MOCK_DELAY MOCK_EXIT MOCK_OUTPUT
  set +e
  output="$(echo '{"transcript_path":"/nonexistent"}' | bash "$HOOK_STOP" 2>&1)"
  rc=$?
  set -e
  assert_eq "exits 0 when disabled" "0" "$rc"
  assert_eq "no output when disabled" "" "$output"
}

test_stop_hook_allow() {
  echo "▶ stop hook: ALLOW response → exit 0, no decision JSON"
  reset_jobs_dir
  export COPILOT_STOP_REVIEW=true
  export MOCK_OUTPUT="ALLOW: nothing to gate, previous turn made no edits"
  unset MOCK_DELAY MOCK_EXIT
  fake_transcript="$TMPROOT/fake-transcript.jsonl"
  printf '%s\n' '{"message":{"role":"assistant","content":"OK done"}}' > "$fake_transcript"
  set +e
  output="$(printf '{"transcript_path":"%s"}' "$fake_transcript" | bash "$HOOK_STOP" 2>&1)"
  rc=$?
  set -e
  assert_eq "exits 0 on ALLOW" "0" "$rc"
  if echo "$output" | grep -q '"decision"'; then
    fail "ALLOW should not emit decision JSON"
  else
    ok "ALLOW emits no decision JSON"
  fi
  unset COPILOT_STOP_REVIEW MOCK_OUTPUT
}

test_stop_hook_block() {
  echo "▶ stop hook: BLOCK response → emits decision JSON"
  reset_jobs_dir
  export COPILOT_STOP_REVIEW=true
  export MOCK_OUTPUT="BLOCK: missing tests for the new auth path"
  unset MOCK_DELAY MOCK_EXIT
  fake_transcript="$TMPROOT/fake-transcript.jsonl"
  printf '%s\n' '{"message":{"role":"assistant","content":"made changes to auth.ts"}}' > "$fake_transcript"
  set +e
  output="$(printf '{"transcript_path":"%s"}' "$fake_transcript" | bash "$HOOK_STOP" 2>&1)"
  set -e
  assert_contains "emits block decision" "$output" "\"decision\": \"block\""
  assert_contains "reason includes BLOCK message" "$output" "missing tests"
  unset COPILOT_STOP_REVIEW MOCK_OUTPUT
}

# ─── Tests: flag passthrough ─────────────────────────────────────

test_review_passes_silent_flag() {
  echo "▶ review: -s is auto-added (clean output for relay)"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT
  output="$(bash "$COMPANION" review --base main "auth" 2>&1)"
  if echo "$output" | grep -E '^ARGS=.* -s( |$)' >/dev/null; then
    ok "review passes -s"
  else
    fail "review should auto-add -s"
  fi
}

test_plan_passes_silent_flag() {
  echo "▶ plan: -s is auto-added"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT
  output="$(bash "$COMPANION" plan "add metrics" 2>&1)"
  assert_contains "ARGS includes -s" "$output" " -s"
}

test_rescue_does_not_pass_silent() {
  echo "▶ rescue --wait: does NOT add -s (full output preserved)"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --wait "do it" 2>&1)"
  if echo "$output" | grep -E '^ARGS=.* -s( |$)' >/dev/null; then
    fail "rescue should not pass -s"
  else
    ok "rescue --wait does not pass -s"
  fi
}

test_rescue_passes_resume_value() {
  echo "▶ rescue: --resume=ID is forwarded"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --wait --resume=session-abc "follow up" 2>&1)"
  assert_contains "--resume=session-abc forwarded" "$output" "--resume=session-abc"
}

test_rescue_passes_bare_resume() {
  echo "▶ rescue: bare --resume is forwarded"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --wait --resume "follow up" 2>&1)"
  if echo "$output" | grep -E 'ARGS=.* --resume( |$)' >/dev/null; then
    ok "bare --resume forwarded"
  else
    fail "bare --resume not in args"
  fi
}

test_rescue_passes_continue_flag() {
  echo "▶ rescue: --continue is forwarded"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --wait --continue "more please" 2>&1)"
  if echo "$output" | grep -E 'ARGS=.* --continue( |$)' >/dev/null; then
    ok "--continue forwarded"
  else
    fail "--continue not in args"
  fi
}

test_rescue_passes_name_flag() {
  echo "▶ rescue: --name NAME is forwarded"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --wait --name auth-fix "fix the auth bug" 2>&1)"
  assert_contains "--name forwarded" "$output" "--name auth-fix"
}

test_rescue_passes_short_n_name() {
  echo "▶ rescue: -n NAME is forwarded as --name NAME"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --wait -n short-name "do x" 2>&1)"
  assert_contains "-n becomes --name" "$output" "--name short-name"
}

test_rescue_passes_effort_flag() {
  echo "▶ rescue: --effort high is forwarded"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --wait --effort high "deep think" 2>&1)"
  assert_contains "--effort high forwarded" "$output" "--effort high"
}

test_rescue_passes_reasoning_effort_alias() {
  echo "▶ rescue: --reasoning-effort=medium is forwarded as --effort medium"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --wait --reasoning-effort=medium "moderate" 2>&1)"
  assert_contains "alias normalized to --effort" "$output" "--effort medium"
}

test_rescue_passes_allow_tool() {
  echo "▶ rescue: --allow-tool with rich pattern is forwarded as --allow-tool=PATTERN"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --wait \
    --allow-tool 'shell(git:*)' \
    --allow-tool='write(src/*.ts)' \
    "fix things" 2>&1)"
  assert_contains "first --allow-tool forwarded" "$output" "--allow-tool=shell(git:*)"
  assert_contains "second --allow-tool forwarded" "$output" "--allow-tool=write(src/*.ts)"
}

test_rescue_passes_deny_tool() {
  echo "▶ rescue: --deny-tool 'shell(git push)' is forwarded"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --wait \
    --deny-tool 'shell(git push)' \
    "rework auth" 2>&1)"
  assert_contains "--deny-tool forwarded" "$output" "--deny-tool=shell(git push)"
}

test_rescue_passes_share_gist() {
  echo "▶ rescue: --share-gist replaces default --share=path"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --share-gist "publish me" 2>&1)"
  job_id="$(echo "$output" | grep -m1 '^JOB_ID=' | cut -d= -f2)"
  job_dir="$TMPROOT/jobs/$job_id"
  wait_until "[[ -f '$job_dir/exit_code' ]]" 5 || true
  if grep -qF "ARGS=" "$job_dir/log" && grep -qF -- "--share-gist" "$job_dir/log"; then
    ok "--share-gist forwarded"
  else
    fail "--share-gist not in dispatched ARGS"
  fi
  if grep -qF -- "--share " "$job_dir/log"; then
    fail "--share should not also be passed when --share-gist is set"
  else
    ok "--share suppressed when --share-gist set"
  fi
}

test_rescue_read_only_omits_allow_all_tools() {
  echo "▶ rescue --read-only: does NOT pass --allow-all-tools"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --wait --read-only "consult only" 2>&1)"
  if echo "$output" | grep -F -- "--allow-all-tools" >/dev/null; then
    fail "--read-only should suppress --allow-all-tools"
  else
    ok "--allow-all-tools omitted in --read-only mode"
  fi
}

test_rescue_default_passes_allow_all_tools() {
  echo "▶ rescue (write-capable default): --allow-all-tools IS passed"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT MOCK_SHARE_OUTPUT
  output="$(bash "$COMPANION" rescue --wait "fix it" 2>&1)"
  assert_contains "--allow-all-tools present" "$output" "--allow-all-tools"
}

test_review_passes_model() {
  echo "▶ review: --model passes through"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT
  output="$(bash "$COMPANION" review --model claude-haiku-4.5 "fast" 2>&1)"
  assert_contains "--model claude-haiku-4.5 forwarded" "$output" "--model claude-haiku-4.5"
}

test_review_passes_add_dir() {
  echo "▶ review: --add-dir passes through (repeatable)"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT
  output="$(bash "$COMPANION" review --add-dir /tmp/a --add-dir /tmp/b "scan" 2>&1)"
  assert_contains "first --add-dir forwarded" "$output" "--add-dir /tmp/a"
  assert_contains "second --add-dir forwarded" "$output" "--add-dir /tmp/b"
}

test_session_cleanup_hook_runs() {
  echo "▶ session-end cleanup hook runs and exits 0"
  reset_jobs_dir
  unset MOCK_DELAY MOCK_EXIT MOCK_OUTPUT
  set +e
  output="$(echo '' | bash "$HOOK_CLEANUP" 2>&1)"
  rc=$?
  set -e
  assert_eq "exits 0" "0" "$rc"
}

# ─── Run ───────────────────────────────────────────────────────

echo "═══ copilot plugin integration tests ═══"
echo

test_dispatcher_unknown_subcommand;       echo
test_dispatcher_no_args;                  echo
test_setup_runs;                          echo
test_review_uses_prompt_template;         echo
test_review_strips_exec_flags;            echo
test_adversarial_review_uses_own_template;echo
test_plan_uses_template;                  echo
test_plan_requires_request;               echo
test_rescue_dispatch_creates_job;         echo
test_rescue_wait_streams_output;          echo
test_rescue_task_alias;                   echo
test_rescue_no_task_errors;               echo
test_status_done;                         echo
test_status_failed;                       echo
test_result_prefers_share;                echo
test_result_default_is_latest;            echo
test_list_shows_jobs;                     echo
test_cancel_running_job;                  echo
test_cancel_finished_is_noop;             echo
test_cleanup_removes_old_jobs;            echo
test_review_passes_silent_flag;           echo
test_plan_passes_silent_flag;             echo
test_rescue_does_not_pass_silent;         echo
test_rescue_passes_resume_value;          echo
test_rescue_passes_bare_resume;           echo
test_rescue_passes_continue_flag;         echo
test_rescue_passes_name_flag;             echo
test_rescue_passes_short_n_name;          echo
test_rescue_passes_effort_flag;           echo
test_rescue_passes_reasoning_effort_alias;echo
test_rescue_passes_allow_tool;            echo
test_rescue_passes_deny_tool;             echo
test_rescue_passes_share_gist;            echo
test_rescue_read_only_omits_allow_all_tools; echo
test_rescue_default_passes_allow_all_tools;  echo
test_review_passes_model;                 echo
test_review_passes_add_dir;               echo
test_stop_hook_skipped_when_disabled;     echo
test_stop_hook_allow;                     echo
test_stop_hook_block;                     echo
test_session_cleanup_hook_runs

echo
echo "═══ Results: $PASS passed, $FAIL failed ═══"
if (( FAIL > 0 )); then
  echo
  echo "Failures:"; echo -e "$ERRORS"
  exit 1
fi
