#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# _run-job.sh — internal supervisor for backgrounded Copilot jobs.
#
# Invoked by lib/jobs.sh::cmd_rescue via setsid. Runs the copilot
# binary, captures its exit code into $JOB_DIR/exit_code, and exits.
#
# Usage (internal): _run-job.sh <job_dir> <copilot_bin> [args...]
# ─────────────────────────────────────────────────────────────────
set -uo pipefail

if [[ $# -lt 2 ]]; then
  echo "_run-job.sh: expected at least <job_dir> and <binary>" >&2
  exit 64
fi

JOB_DIR="$1"; shift

# We do NOT set -e here: we want to record the exit code regardless.
"$@" >> "$JOB_DIR/log" 2>&1
EXIT_CODE=$?

# Atomic write so a concurrent reader either sees nothing or the full code.
TMP="$JOB_DIR/exit_code.tmp"
echo "$EXIT_CODE" > "$TMP"
mv "$TMP" "$JOB_DIR/exit_code"

exit "$EXIT_CODE"
