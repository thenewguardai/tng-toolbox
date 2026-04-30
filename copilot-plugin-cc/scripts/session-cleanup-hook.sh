#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# session-cleanup-hook.sh — SessionEnd hook.
#
# Removes finished copilot job directories older than
# COPILOT_JOB_RETENTION_DAYS (default 14). Always exits 0 so a
# cleanup hiccup never blocks session shutdown.
# ─────────────────────────────────────────────────────────────────
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Drain stdin so we don't deadlock if the hook driver is piping anything.
cat >/dev/null 2>&1 || true

bash "$SCRIPT_DIR/copilot-companion.sh" cleanup >/dev/null 2>&1 || true
exit 0
