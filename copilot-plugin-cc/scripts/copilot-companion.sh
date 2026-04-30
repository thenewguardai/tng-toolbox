#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# copilot-companion.sh — single dispatcher for the copilot plugin.
#
# Slash commands and the rescue subagent invoke this script with a
# subcommand name and arguments. The internal lib/ modules implement
# each subcommand.
#
# Subcommands:
#   setup                  install + auth check
#   review [args]          stock code review (read-only)
#   adversarial-review     design-challenging review (read-only)
#   plan [args]            implementation plan (read-only)
#   rescue [args]          delegate work — sync (--wait) or async (--background, default)
#   status [JOB_ID]        backgrounded job status
#   result [JOB_ID]        backgrounded job transcript
#   cancel [JOB_ID]        cancel a running job
#   list                   list all known jobs
#   cleanup [--days N]     remove finished jobs older than N days (default 14)
# ─────────────────────────────────────────────────────────────────
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/lib"

# shellcheck source=lib/common.sh
source "$LIB_DIR/common.sh"

if [[ $# -lt 1 ]]; then
  echo "Usage: copilot-companion.sh {setup|review|adversarial-review|plan|rescue|status|result|cancel|list|cleanup} [args]" >&2
  exit 2
fi

sub="$1"; shift

case "$sub" in
  setup)
    # shellcheck source=lib/check.sh
    source "$LIB_DIR/check.sh"
    cmd_setup "$@"
    ;;
  review)
    # shellcheck source=lib/run.sh
    source "$LIB_DIR/run.sh"
    cmd_review "$@"
    ;;
  adversarial-review)
    # shellcheck source=lib/run.sh
    source "$LIB_DIR/run.sh"
    cmd_adversarial_review "$@"
    ;;
  plan)
    # shellcheck source=lib/run.sh
    source "$LIB_DIR/run.sh"
    cmd_plan "$@"
    ;;
  rescue|task)
    # shellcheck source=lib/jobs.sh
    source "$LIB_DIR/jobs.sh"
    cmd_rescue "$@"
    ;;
  status)
    # shellcheck source=lib/jobs.sh
    source "$LIB_DIR/jobs.sh"
    cmd_status "$@"
    ;;
  result)
    # shellcheck source=lib/jobs.sh
    source "$LIB_DIR/jobs.sh"
    cmd_result "$@"
    ;;
  cancel)
    # shellcheck source=lib/jobs.sh
    source "$LIB_DIR/jobs.sh"
    cmd_cancel "$@"
    ;;
  list)
    # shellcheck source=lib/jobs.sh
    source "$LIB_DIR/jobs.sh"
    cmd_list "$@"
    ;;
  cleanup)
    # shellcheck source=lib/jobs.sh
    source "$LIB_DIR/jobs.sh"
    cmd_cleanup "$@"
    ;;
  *)
    echo "Unknown subcommand: $sub" >&2
    echo "Run with no args to see usage." >&2
    exit 2
    ;;
esac
