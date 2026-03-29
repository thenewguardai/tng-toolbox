#!/usr/bin/env python3
"""
format-transcript.py — Convert Claude Code session JSONL to readable conversation.

Reads a session transcript from stdin, filters to messages after --since timestamp,
and outputs a formatted conversation with user prompts and assistant reasoning.
Tool calls are summarized compactly. Large transcripts are truncated to --max-kb.

Part of chronicle (tng-toolbox).
"""

import json
import sys
import argparse
from datetime import datetime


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


def summarize_tool(block: dict):
    """Return a one-line summary of a tool_use block, or None to skip."""
    tool = block.get("name", "?")
    inp = block.get("input", {})

    if tool in ("Read", "View"):
        path = inp.get("file_path") or inp.get("path") or "?"
        return "[Read %s]" % path
    if tool == "Bash":
        cmd = inp.get("command", "?")
        if len(cmd) > 80:
            cmd = cmd[:77] + "..."
        return "[$ %s]" % cmd
    if tool in ("Write", "Edit", "MultiEdit"):
        path = inp.get("file_path") or "?"
        return "[%s %s]" % (tool, path)
    if tool in ("Grep", "Glob", "Search"):
        pattern = inp.get("pattern") or inp.get("query") or inp.get("path") or "?"
        return "[%s %s]" % (tool, pattern)
    if tool == "Agent":
        task = (inp.get("prompt") or inp.get("description") or "?")[:60]
        return "[Subagent: %s]" % task
    if tool == "WebSearch":
        query = inp.get("query", "?")
        return "[WebSearch: %s]" % query
    if tool == "WebFetch":
        url = inp.get("url", "?")
        return "[WebFetch %s]" % url
    if tool == "Skill":
        skill = inp.get("skill", "?")
        return "[Skill: %s]" % skill
    if tool == "NotebookEdit":
        path = inp.get("notebook_path") or inp.get("file_path") or "?"
        return "[NotebookEdit %s]" % path
    if tool in ("tool_result", "TaskCreate", "TaskUpdate", "TaskGet",
                "TaskList", "TaskStop", "AskUserQuestion"):
        return None
    return "[%s]" % tool


def format_session(lines, since, max_bytes):
    """Format JSONL lines into a readable conversation."""
    output = []

    for raw_line in lines:
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        try:
            msg = json.loads(raw_line)
        except json.JSONDecodeError:
            continue

        # Claude Code JSONL wraps messages in an outer envelope with metadata.
        # Unwrap: pull role/content from the inner message, keep outer timestamp.
        if "message" in msg and isinstance(msg["message"], dict):
            inner = msg["message"]
            if "content" in inner:
                msg["content"] = inner["content"]
            if "role" in inner:
                msg["role"] = inner["role"]

        # Timestamp filter
        ts = parse_timestamp(msg)
        if since > 0 and ts > 0 and ts < since:
            continue

        role = msg.get("role") or msg.get("type", "")

        if role == "user":
            text = extract_text(msg.get("content", ""))
            if text:
                # Skip internal system-ish messages
                if text.startswith("{") and '"type"' in text[:50]:
                    continue
                output.append("👤 %s" % text)

        elif role == "assistant":
            content = msg.get("content", "")
            if isinstance(content, str) and content.strip():
                output.append("🤖 %s" % content.strip())
            elif isinstance(content, list):
                parts = []
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text":
                        text = block.get("text", "").strip()
                        if text:
                            parts.append(text)
                    elif block.get("type") == "tool_use":
                        summary = summarize_tool(block)
                        if summary:
                            parts.append("  %s" % summary)
                if parts:
                    output.append("🤖 " + "\n   ".join(parts))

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
