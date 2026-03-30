#!/usr/bin/env python3
"""
format-transcript.py — Convert Claude Code session JSONL to readable conversation.

Reads a session transcript from stdin, filters to messages after --since timestamp,
and outputs a formatted conversation with user prompts and assistant reasoning.
Tool calls are summarized compactly with brief output excerpts.
Per-message timestamps shown as HH:MM with relative elapsed time.

Part of chronicle (tng-toolbox).
"""

import json
import re
import sys
import argparse
from datetime import datetime, timezone


# ── Sensitive data patterns ─────────────────────────────────────

# File paths that should never have their content excerpted
SENSITIVE_PATH_PATTERNS = re.compile(
    r"(\.env($|\.)|\.secret$|\.pem$|\.key$|\.p12$|\.pfx$|"
    r"\.jks$|\.keystore$|id_rsa|id_ed25519|\.npmrc$|\.pypirc$|"
    r"\.netrc$|\.pgpass$|\.my\.cnf$|"
    r"credentials\.json$|service.account\.json$)",
    re.IGNORECASE,
)

# Content patterns that look like secrets — applied to excerpts and command text
SECRET_VALUE_PATTERNS = re.compile(
    r"("
    # API keys and tokens (common prefixes with 20+ char suffix)
    r"(?:sk|pk|ghp|gho|ghu|ghs|ghr|glpat|xox[bpsar]|AKIA|eyJ)"
    r"[_\-]?[A-Za-z0-9/+=]{20,}"
    r"|"
    # Connection strings with credentials
    r"(?:postgres|mysql|mongodb|redis|amqp|smtp)://[^\s]*:[^\s]*@"
    r"|"
    # Explicit secret assignments (KEY=value pattern)
    r"(?:PASSWORD|SECRET_KEY|SECRET|API_KEY|PRIVATE_KEY)"
    r"\s*[=:]\s*\S+"
    r"|"
    # AWS access keys (exact format)
    r"AKIA[0-9A-Z]{16}"
    r")"
)


def redact_secrets(text: str) -> str:
    """Replace detected secret patterns with [REDACTED]."""
    if not text:
        return text
    return SECRET_VALUE_PATTERNS.sub("[REDACTED]", text)


def is_sensitive_path(path: str) -> bool:
    """Return True if the file path likely contains secrets."""
    return bool(SENSITIVE_PATH_PATTERNS.search(path))


def parse_timestamp(msg: dict) -> float:
    """Extract a Unix timestamp from a message, trying common field names."""
    for field in ("timestamp", "createdAt", "created_at"):
        val = msg.get(field)
        if val is None:
            continue
        if isinstance(val, (int, float)):
            return val / 1000 if val > 1e12 else val
        if isinstance(val, str):
            try:
                dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
                return dt.timestamp()
            except ValueError:
                continue
    return 0.0


def format_time(ts: float, base_ts: float) -> str:
    """Format a timestamp as 'HH:MM (+M:SS)' relative to base_ts."""
    if ts <= 0:
        return ""
    try:
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        wall = dt.strftime("%H:%M")
    except (OSError, ValueError):
        return ""

    if base_ts > 0:
        elapsed = max(0, int(ts - base_ts))
        minutes, seconds = divmod(elapsed, 60)
        return "%s (+%d:%02d)" % (wall, minutes, seconds)
    return wall


def extract_text(content) -> str:
    """Pull plain text from a message content field (string or block list)."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text", "").strip()
                if text:
                    parts.append(text)
        return " ".join(parts)
    return ""


def is_human_prompt(msg: dict) -> bool:
    """Return True if this user message contains actual human-typed text (not a tool result)."""
    role = msg.get("role") or msg.get("type", "")
    if role != "user":
        return False
    content = msg.get("content", "")
    if isinstance(content, str) and content.strip():
        return True
    if isinstance(content, list):
        has_text = False
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "tool_result":
                    return False
                if block.get("type") == "text" and block.get("text", "").strip():
                    has_text = True
        return has_text
    return False


def extract_tool_result_excerpt(msg: dict) -> str:
    """Extract a one-line excerpt from a tool result message."""
    # Try the toolUseResult field first (has structured stdout/stderr)
    tool_result = msg.get("toolUseResult", {})
    if isinstance(tool_result, dict):
        stdout = tool_result.get("stdout", "")
        if stdout:
            first_line = stdout.strip().split("\n")[0]
            if len(first_line) > 80:
                first_line = first_line[:77] + "..."
            return first_line

    # Fall back to content blocks
    content = msg.get("content", "")
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                text = block.get("content", "")
                if isinstance(text, str) and text.strip():
                    first_line = text.strip().split("\n")[0]
                    if len(first_line) > 80:
                        first_line = first_line[:77] + "..."
                    return first_line
    return ""


def summarize_tool(block: dict, pending_result: str = "") -> str:
    """Return a one-line summary of a tool_use block, or None to skip.

    If pending_result is provided, appends a brief excerpt of the tool output.
    """
    tool = block.get("name", "?")
    inp = block.get("input", {})
    suffix = ""
    if pending_result:
        suffix = " → %s" % pending_result

    if tool in ("Read", "View"):
        path = inp.get("file_path") or inp.get("path") or "?"
        if is_sensitive_path(path):
            return "[Read %s] → [contents redacted]" % path
        return "[Read %s]%s" % (path, suffix)
    if tool == "Bash":
        cmd = inp.get("command", "?")
        cmd = redact_secrets(cmd)
        if len(cmd) > 80:
            cmd = cmd[:77] + "..."
        return "[$ %s]%s" % (cmd, redact_secrets(suffix))
    if tool in ("Write", "Edit", "MultiEdit"):
        path = inp.get("file_path") or "?"
        return "[%s %s]%s" % (tool, path, suffix)
    if tool in ("Grep", "Glob", "Search"):
        pattern = inp.get("pattern") or inp.get("query") or inp.get("path") or "?"
        return "[%s %s]%s" % (tool, pattern, suffix)
    if tool == "Agent":
        task = (inp.get("prompt") or inp.get("description") or "?")[:60]
        return "[Subagent: %s]%s" % (task, suffix)
    if tool == "WebSearch":
        query = inp.get("query", "?")
        return "[WebSearch: %s]%s" % (query, suffix)
    if tool == "WebFetch":
        url = inp.get("url", "?")
        return "[WebFetch %s]%s" % (url, suffix)
    if tool == "Skill":
        skill = inp.get("skill", "?")
        return "[Skill: %s]%s" % (skill, suffix)
    if tool == "NotebookEdit":
        path = inp.get("notebook_path") or inp.get("file_path") or "?"
        return "[NotebookEdit %s]%s" % (path, suffix)
    if tool in ("tool_result", "TaskCreate", "TaskUpdate", "TaskGet",
                "TaskList", "TaskStop", "AskUserQuestion"):
        return None
    return "[%s]%s" % (tool, suffix)


def _parse_messages(lines):
    """Parse and unwrap JSONL lines into normalized message dicts."""
    messages = []
    for raw_line in lines:
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        try:
            msg = json.loads(raw_line)
        except json.JSONDecodeError:
            continue

        # Claude Code JSONL wraps messages in an outer envelope with metadata.
        # Unwrap: pull role/content from the inner message, keep outer timestamp
        # and metadata (toolUseResult, etc.).
        if "message" in msg and isinstance(msg["message"], dict):
            inner = msg["message"]
            if "content" in inner:
                msg["content"] = inner["content"]
            if "role" in inner:
                msg["role"] = inner["role"]

        messages.append(msg)
    return messages


def format_session(lines, since, max_bytes):
    """Format JSONL lines into a readable conversation."""
    messages = _parse_messages(lines)

    # ── Find the triggering human prompt ────────────────────────
    # The human prompt that triggered the work often predates the --since
    # cutoff (user types prompt → previous commit lands → Claude works →
    # new commit). Only look back if there are no human prompts already
    # within the window — otherwise the trigger is already included.
    trigger_index = None
    if since > 0:
        has_human_in_window = any(
            is_human_prompt(m)
            for m in messages
            if parse_timestamp(m) == 0 or parse_timestamp(m) >= since
        )
        has_anything_in_window = any(
            parse_timestamp(m) == 0 or parse_timestamp(m) >= since
            for m in messages
        )
        if not has_human_in_window and has_anything_in_window:
            for i in range(len(messages) - 1, -1, -1):
                msg = messages[i]
                ts = parse_timestamp(msg)
                if ts > 0 and ts < since and is_human_prompt(msg):
                    trigger_index = i
                    break

    # ── Build tool result lookup ────────────────────────────────
    # Map tool_use_id → brief output excerpt so we can annotate tool calls.
    tool_results = {}
    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    tool_id = block.get("tool_use_id", "")
                    if tool_id:
                        excerpt = extract_tool_result_excerpt(msg)
                        if excerpt:
                            tool_results[tool_id] = excerpt

    # ── Format messages ─────────────────────────────────────────
    output = []
    base_ts = 0.0  # First message timestamp, for relative time

    for i, msg in enumerate(messages):
        ts = parse_timestamp(msg)

        # Apply the --since filter, but allow the trigger prompt through
        if since > 0 and ts > 0 and ts < since:
            if i != trigger_index:
                continue

        role = msg.get("role") or msg.get("type", "")

        # Track base timestamp for relative time display
        if base_ts == 0.0 and ts > 0 and (role in ("user", "assistant")):
            base_ts = ts

        time_str = format_time(ts, base_ts)
        time_prefix = "%s  " % time_str if time_str else ""

        if role == "user":
            # Only show actual human-typed prompts, not tool results
            if not is_human_prompt(msg):
                continue
            text = extract_text(msg.get("content", ""))
            if text:
                # Skip internal system-ish messages
                if text.startswith("{") and '"type"' in text[:50]:
                    continue
                output.append("👤 %s%s" % (time_prefix, redact_secrets(text)))

        elif role == "assistant":
            content = msg.get("content", "")
            if isinstance(content, str) and content.strip():
                output.append("🤖 %s%s" % (time_prefix, redact_secrets(content.strip())))
            elif isinstance(content, list):
                parts = []
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text":
                        text = block.get("text", "").strip()
                        if text:
                            parts.append(redact_secrets(text))
                    elif block.get("type") == "tool_use":
                        tool_id = block.get("id", "")
                        excerpt = tool_results.get(tool_id, "")
                        summary = summarize_tool(block, pending_result=excerpt)
                        if summary:
                            parts.append("  %s" % summary)
                if parts:
                    output.append("🤖 %s%s" % (time_prefix, "\n   ".join(parts)))

    if not output:
        return "empty"

    # Assemble and truncate
    result = "\n\n".join(output)
    result_bytes = result.encode("utf-8")

    if len(result_bytes) > max_bytes:
        cap = max_bytes // 3
        head = result_bytes[:cap].decode("utf-8", errors="ignore")
        tail = result_bytes[-cap:].decode("utf-8", errors="ignore")

        # Clean up partial lines at split boundaries
        if "\n" in head:
            head = head[: head.rfind("\n")]
        if "\n" in tail:
            tail = tail[tail.index("\n"):]

        result = (
            head
            + "\n\n   ... [truncated — run: git notes --ref=refs/notes/chronicle-full show <sha>] ...\n\n"
            + tail
        )

    return result


def main():
    parser = argparse.ArgumentParser(description="Format Claude Code session transcript")
    parser.add_argument(
        "--max-kb",
        type=int,
        default=20,
        help="Maximum summary size in KB (default: 20)",
    )
    parser.add_argument(
        "--since",
        type=float,
        default=0,
        help="Only include messages after this Unix timestamp",
    )
    args = parser.parse_args()

    lines = sys.stdin.readlines()
    result = format_session(lines, since=args.since, max_bytes=args.max_kb * 1024)
    print(result)


if __name__ == "__main__":
    main()
