#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# stop-review-gate-hook.sh — opt-in Stop hook.
#
# When COPILOT_STOP_REVIEW=true is set, run a Copilot review of the
# previous Claude turn before allowing the session to stop. The first
# line of Copilot's response is `ALLOW: ...` or `BLOCK: ...`; we
# translate that into a Claude Code hook decision.
#
# When the env var is unset or "false", we exit 0 immediately so the
# hook is effectively a no-op for users who haven't opted in.
# ─────────────────────────────────────────────────────────────────
set -uo pipefail

if [[ "${COPILOT_STOP_REVIEW:-false}" != "true" ]]; then
  exit 0
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

COPILOT_BIN="$(copilot_find_bin)"
if [[ -z "$COPILOT_BIN" ]]; then
  # Don't block stop if copilot isn't installed; just bail.
  exit 0
fi

# Read the hook input from stdin: contains transcript_path among other fields.
HOOK_INPUT=$(cat)
TRANSCRIPT_PATH=$(echo "$HOOK_INPUT" | jq -r '.transcript_path // empty' 2>/dev/null)

if [[ -z "$TRANSCRIPT_PATH" || ! -f "$TRANSCRIPT_PATH" ]]; then
  # Without a transcript we can't gate intelligently — allow the stop.
  exit 0
fi

# Pull the last assistant turn's content as a single string. Tail-read
# is cheap; the JSONL grows over the session.
LAST_RESPONSE=$(python3 - "$TRANSCRIPT_PATH" <<'PY' 2>/dev/null
import json, sys
path = sys.argv[1]
last_assistant = ""
try:
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            msg = obj.get("message", obj)
            if msg.get("role") == "assistant":
                content = msg.get("content", "")
                if isinstance(content, str):
                    last_assistant = content
                elif isinstance(content, list):
                    parts = []
                    for blk in content:
                        if isinstance(blk, dict) and blk.get("type") == "text":
                            parts.append(blk.get("text", ""))
                    last_assistant = "\n".join(parts)
except OSError:
    pass
print(last_assistant)
PY
)

if [[ -z "$LAST_RESPONSE" ]]; then
  exit 0
fi

PROMPT_TMPL=$(copilot_load_prompt stop-review-gate "CLAUDE_RESPONSE_BLOCK=$LAST_RESPONSE")

# Run copilot read-only with a short timeout; redirect stderr to /dev/null
# so we don't leak warnings into the hook decision.
RESULT=$("$COPILOT_BIN" -p "$PROMPT_TMPL" --no-ask-user 2>/dev/null || true)

# The prompt asks Copilot for ALLOW: / BLOCK: as its first line, but
# in practice models often emit some preamble. Scan for the first line
# that starts with the expected verdict tokens.
VERDICT_LINE=$(echo "$RESULT" | awk '
  /^[[:space:]]*ALLOW:/ { print; exit }
  /^[[:space:]]*BLOCK:/ { print; exit }
')

case "$VERDICT_LINE" in
  ALLOW:*)
    exit 0
    ;;
  BLOCK:*)
    REASON="${VERDICT_LINE#BLOCK:}"
    REASON="${REASON# }"
    # Hook decision: block stop and surface reason to Claude.
    jq -n --arg reason "$REASON" \
      '{decision: "block", reason: ("copilot stop-review: " + $reason)}'
    exit 0
    ;;
  *)
    # Malformed response — don't gate, just allow.
    exit 0
    ;;
esac
