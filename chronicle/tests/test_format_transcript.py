#!/usr/bin/env python3
"""Tests for format-transcript.py"""

import importlib.util
import json
import os
import unittest

# Load format-transcript.py despite the hyphen in the filename
_script_path = os.path.join(
    os.path.dirname(__file__), "..", "scripts", "format-transcript.py"
)
_spec = importlib.util.spec_from_file_location("format_transcript", _script_path)
fmt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fmt)

parse_timestamp = fmt.parse_timestamp
extract_text = fmt.extract_text
summarize_tool = fmt.summarize_tool
format_session = fmt.format_session


# ── parse_timestamp ─────────────────────────────────────────────


class TestParseTimestamp(unittest.TestCase):
    def test_unix_seconds(self):
        self.assertAlmostEqual(parse_timestamp({"timestamp": 1711461121}), 1711461121)

    def test_unix_milliseconds(self):
        self.assertAlmostEqual(
            parse_timestamp({"timestamp": 1711461121000}), 1711461121
        )

    def test_iso_format_with_z(self):
        ts = parse_timestamp({"timestamp": "2026-03-26T14:32:01Z"})
        self.assertGreater(ts, 0)

    def test_iso_format_with_offset(self):
        ts = parse_timestamp({"timestamp": "2026-03-26T14:32:01+00:00"})
        self.assertGreater(ts, 0)

    def test_created_at_field(self):
        self.assertAlmostEqual(
            parse_timestamp({"createdAt": 1711461121}), 1711461121
        )

    def test_created_at_underscore_field(self):
        self.assertAlmostEqual(
            parse_timestamp({"created_at": 1711461121}), 1711461121
        )

    def test_missing_fields(self):
        self.assertEqual(parse_timestamp({}), 0.0)

    def test_none_value(self):
        self.assertEqual(parse_timestamp({"timestamp": None}), 0.0)

    def test_invalid_string(self):
        self.assertEqual(parse_timestamp({"timestamp": "not-a-date"}), 0.0)

    def test_field_priority(self):
        # "timestamp" should be checked first
        msg = {"timestamp": 100, "createdAt": 200}
        self.assertAlmostEqual(parse_timestamp(msg), 100)


# ── extract_text ────────────────────────────────────────────────


class TestExtractText(unittest.TestCase):
    def test_string_content(self):
        self.assertEqual(extract_text("hello world"), "hello world")

    def test_strips_whitespace(self):
        self.assertEqual(extract_text("  hello  "), "hello")

    def test_block_list_single(self):
        blocks = [{"type": "text", "text": "hello"}]
        self.assertEqual(extract_text(blocks), "hello")

    def test_block_list_multiple(self):
        blocks = [
            {"type": "text", "text": "hello"},
            {"type": "text", "text": "world"},
        ]
        self.assertEqual(extract_text(blocks), "hello world")

    def test_block_list_skips_non_text(self):
        blocks = [
            {"type": "text", "text": "hello"},
            {"type": "tool_use", "name": "Bash"},
            {"type": "text", "text": "world"},
        ]
        self.assertEqual(extract_text(blocks), "hello world")

    def test_empty_list(self):
        self.assertEqual(extract_text([]), "")

    def test_none(self):
        self.assertEqual(extract_text(None), "")

    def test_integer(self):
        self.assertEqual(extract_text(42), "")

    def test_empty_text_blocks_skipped(self):
        blocks = [{"type": "text", "text": ""}, {"type": "text", "text": "real"}]
        self.assertEqual(extract_text(blocks), "real")


# ── summarize_tool ──────────────────────────────────────────────


class TestSummarizeTool(unittest.TestCase):
    def test_read_with_file_path(self):
        block = {"name": "Read", "input": {"file_path": "/foo/bar.py"}}
        self.assertEqual(summarize_tool(block), "[Read /foo/bar.py]")

    def test_read_with_path_fallback(self):
        block = {"name": "Read", "input": {"path": "/alt.py"}}
        self.assertEqual(summarize_tool(block), "[Read /alt.py]")

    def test_view_tool(self):
        block = {"name": "View", "input": {"file_path": "/x.py"}}
        self.assertEqual(summarize_tool(block), "[Read /x.py]")

    def test_bash_short_command(self):
        block = {"name": "Bash", "input": {"command": "ls -la"}}
        self.assertEqual(summarize_tool(block), "[$ ls -la]")

    def test_bash_long_command_truncated(self):
        long_cmd = "a" * 100
        block = {"name": "Bash", "input": {"command": long_cmd}}
        result = summarize_tool(block)
        self.assertTrue(result.endswith("...]"))
        self.assertLessEqual(len(result), 90)

    def test_write_tool(self):
        block = {"name": "Write", "input": {"file_path": "/out.py"}}
        self.assertEqual(summarize_tool(block), "[Write /out.py]")

    def test_edit_tool(self):
        block = {"name": "Edit", "input": {"file_path": "/out.py"}}
        self.assertEqual(summarize_tool(block), "[Edit /out.py]")

    def test_multi_edit_tool(self):
        block = {"name": "MultiEdit", "input": {"file_path": "/out.py"}}
        self.assertEqual(summarize_tool(block), "[MultiEdit /out.py]")

    def test_grep_tool(self):
        block = {"name": "Grep", "input": {"pattern": "TODO"}}
        self.assertEqual(summarize_tool(block), "[Grep TODO]")

    def test_glob_tool(self):
        block = {"name": "Glob", "input": {"pattern": "**/*.py"}}
        self.assertEqual(summarize_tool(block), "[Glob **/*.py]")

    def test_search_with_query(self):
        block = {"name": "Search", "input": {"query": "auth handler"}}
        self.assertEqual(summarize_tool(block), "[Search auth handler]")

    # Agent tool — the field-mismatch fix
    def test_agent_with_prompt(self):
        block = {"name": "Agent", "input": {"prompt": "Find the bug in auth"}}
        self.assertEqual(summarize_tool(block), "[Subagent: Find the bug in auth]")

    def test_agent_with_description(self):
        block = {"name": "Agent", "input": {"description": "Search codebase"}}
        self.assertEqual(summarize_tool(block), "[Subagent: Search codebase]")

    def test_agent_prefers_prompt_over_description(self):
        block = {
            "name": "Agent",
            "input": {"prompt": "from prompt", "description": "from desc"},
        }
        self.assertEqual(summarize_tool(block), "[Subagent: from prompt]")

    def test_agent_empty_input(self):
        block = {"name": "Agent", "input": {}}
        self.assertEqual(summarize_tool(block), "[Subagent: ?]")

    def test_agent_truncates_long_prompt(self):
        block = {"name": "Agent", "input": {"prompt": "x" * 100}}
        result = summarize_tool(block)
        # [Subagent: ] + 60 chars
        self.assertLessEqual(len(result), 75)

    # New tool handlers
    def test_web_search(self):
        block = {"name": "WebSearch", "input": {"query": "python async"}}
        self.assertEqual(summarize_tool(block), "[WebSearch: python async]")

    def test_web_fetch(self):
        block = {"name": "WebFetch", "input": {"url": "https://example.com"}}
        self.assertEqual(summarize_tool(block), "[WebFetch https://example.com]")

    def test_skill(self):
        block = {"name": "Skill", "input": {"skill": "commit"}}
        self.assertEqual(summarize_tool(block), "[Skill: commit]")

    def test_notebook_edit(self):
        block = {"name": "NotebookEdit", "input": {"notebook_path": "/nb.ipynb"}}
        self.assertEqual(summarize_tool(block), "[NotebookEdit /nb.ipynb]")

    # Skipped tools
    def test_tool_result_skipped(self):
        self.assertIsNone(summarize_tool({"name": "tool_result", "input": {}}))

    def test_task_create_skipped(self):
        self.assertIsNone(summarize_tool({"name": "TaskCreate", "input": {}}))

    def test_task_update_skipped(self):
        self.assertIsNone(summarize_tool({"name": "TaskUpdate", "input": {}}))

    def test_ask_user_question_skipped(self):
        self.assertIsNone(summarize_tool({"name": "AskUserQuestion", "input": {}}))

    # Unknown tool fallback
    def test_unknown_tool(self):
        block = {"name": "FutureTool", "input": {}}
        self.assertEqual(summarize_tool(block), "[FutureTool]")

    def test_missing_name(self):
        block = {"input": {}}
        self.assertEqual(summarize_tool(block), "[?]")


# ── format_session ──────────────────────────────────────────────


def _msg(role, content, timestamp=None):
    """Helper: build a JSONL line."""
    msg = {"role": role, "content": content}
    if timestamp is not None:
        msg["timestamp"] = timestamp
    return json.dumps(msg)


class TestFormatSession(unittest.TestCase):
    def test_simple_conversation(self):
        lines = [
            _msg("user", "Fix the bug"),
            _msg("assistant", "I'll look into it"),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("👤 Fix the bug", result)
        self.assertIn("🤖 I'll look into it", result)

    def test_timestamp_filtering(self):
        lines = [
            _msg("user", "Old message", timestamp=100),
            _msg("user", "New message", timestamp=300),
        ]
        result = format_session(lines, since=200, max_bytes=20480)
        self.assertNotIn("Old message", result)
        self.assertIn("New message", result)

    def test_messages_with_zero_timestamp_pass_filter(self):
        # Messages without timestamps should not be filtered out
        lines = [_msg("user", "No timestamp")]
        result = format_session(lines, since=200, max_bytes=20480)
        self.assertIn("No timestamp", result)

    def test_empty_input(self):
        self.assertEqual(format_session([], since=0, max_bytes=20480), "empty")

    def test_only_filtered_messages(self):
        lines = [_msg("user", "Old", timestamp=50)]
        self.assertEqual(format_session(lines, since=100, max_bytes=20480), "empty")

    def test_truncation_produces_marker(self):
        lines = [_msg("user", "x" * 500) for _ in range(20)]
        result = format_session(lines, since=0, max_bytes=1024)
        self.assertIn("truncated", result)

    def test_truncation_ref_hint(self):
        lines = [_msg("user", "x" * 500) for _ in range(20)]
        result = format_session(lines, since=0, max_bytes=1024)
        self.assertIn("refs/notes/chronicle-full", result)

    def test_skips_system_json(self):
        lines = [
            _msg("user", '{"type": "system", "data": "internal"}'),
            _msg("user", "Real message"),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertNotIn("system", result)
        self.assertIn("Real message", result)

    def test_assistant_with_tool_use_blocks(self):
        msg = json.dumps(
            {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "Let me check"},
                    {
                        "type": "tool_use",
                        "name": "Read",
                        "input": {"file_path": "/foo.py"},
                    },
                ],
            }
        )
        result = format_session([msg], since=0, max_bytes=20480)
        self.assertIn("Let me check", result)
        self.assertIn("[Read /foo.py]", result)

    def test_assistant_string_content(self):
        lines = [_msg("assistant", "Simple string response")]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("🤖 Simple string response", result)

    def test_invalid_json_skipped(self):
        lines = ["not json at all", _msg("user", "valid")]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("valid", result)

    def test_blank_lines_skipped(self):
        lines = ["", "  ", _msg("user", "real")]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("real", result)

    def test_multiple_turns(self):
        lines = [
            _msg("user", "Question one"),
            _msg("assistant", "Answer one"),
            _msg("user", "Question two"),
            _msg("assistant", "Answer two"),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        parts = result.split("\n\n")
        self.assertEqual(len(parts), 4)

    def test_skipped_tool_blocks_dont_appear(self):
        msg = json.dumps(
            {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "Working on it"},
                    {
                        "type": "tool_use",
                        "name": "TaskCreate",
                        "input": {"title": "internal"},
                    },
                ],
            }
        )
        result = format_session([msg], since=0, max_bytes=20480)
        self.assertIn("Working on it", result)
        self.assertNotIn("TaskCreate", result)

    def test_unknown_role_ignored(self):
        lines = [
            json.dumps({"role": "system", "content": "You are helpful"}),
            _msg("user", "Hello"),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertNotIn("You are helpful", result)
        self.assertIn("Hello", result)

    def test_nested_message_envelope(self):
        """Claude Code JSONL wraps messages in an outer envelope."""
        lines = [
            json.dumps(
                {
                    "type": "user",
                    "timestamp": "2026-03-29T17:00:00Z",
                    "message": {"role": "user", "content": "Fix the auth bug"},
                }
            ),
            json.dumps(
                {
                    "type": "assistant",
                    "timestamp": "2026-03-29T17:00:05Z",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"type": "text", "text": "Looking into it"},
                            {
                                "type": "tool_use",
                                "name": "Read",
                                "input": {"file_path": "/src/auth.ts"},
                            },
                        ],
                    },
                }
            ),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("👤 Fix the auth bug", result)
        self.assertIn("🤖 Looking into it", result)
        self.assertIn("[Read /src/auth.ts]", result)

    def test_nested_envelope_timestamp_filtering(self):
        """Timestamp from outer envelope should be used for filtering."""
        lines = [
            json.dumps(
                {
                    "type": "user",
                    "timestamp": "2026-03-29T17:00:00Z",
                    "message": {"role": "user", "content": "Old message"},
                }
            ),
            json.dumps(
                {
                    "type": "user",
                    "timestamp": "2026-03-29T18:00:00Z",
                    "message": {"role": "user", "content": "New message"},
                }
            ),
        ]
        # Filter since 17:30 UTC
        from datetime import datetime, timezone

        cutoff = datetime(2026, 3, 29, 17, 30, tzinfo=timezone.utc).timestamp()
        result = format_session(lines, since=cutoff, max_bytes=20480)
        self.assertNotIn("Old message", result)
        self.assertIn("New message", result)


if __name__ == "__main__":
    unittest.main()
