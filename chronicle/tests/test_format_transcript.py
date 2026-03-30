#!/usr/bin/env python3
"""Tests for format-transcript.py"""

import importlib.util
import json
import os
import unittest
from datetime import datetime, timezone

# Load format-transcript.py despite the hyphen in the filename
_script_path = os.path.join(
    os.path.dirname(__file__), "..", "scripts", "format-transcript.py"
)
_spec = importlib.util.spec_from_file_location("format_transcript", _script_path)
fmt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fmt)

parse_timestamp = fmt.parse_timestamp
format_time = fmt.format_time
extract_text = fmt.extract_text
is_human_prompt = fmt.is_human_prompt
is_sensitive_path = fmt.is_sensitive_path
redact_secrets = fmt.redact_secrets
extract_tool_result_excerpt = fmt.extract_tool_result_excerpt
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
        msg = {"timestamp": 100, "createdAt": 200}
        self.assertAlmostEqual(parse_timestamp(msg), 100)


# ── format_time ─────────────────────────────────────────────────


class TestFormatTime(unittest.TestCase):
    def test_zero_timestamp(self):
        self.assertEqual(format_time(0, 0), "")

    def test_wall_clock_only(self):
        ts = datetime(2026, 3, 29, 17, 30, 0, tzinfo=timezone.utc).timestamp()
        result = format_time(ts, 0)
        self.assertEqual(result, "17:30")

    def test_with_relative_time(self):
        base = datetime(2026, 3, 29, 17, 0, 0, tzinfo=timezone.utc).timestamp()
        ts = datetime(2026, 3, 29, 17, 5, 30, tzinfo=timezone.utc).timestamp()
        result = format_time(ts, base)
        self.assertEqual(result, "17:05 (+5:30)")

    def test_zero_elapsed(self):
        ts = datetime(2026, 3, 29, 17, 0, 0, tzinfo=timezone.utc).timestamp()
        result = format_time(ts, ts)
        self.assertEqual(result, "17:00 (+0:00)")


# ── redaction ───────────────────────────────────────────────────


class TestIsSensitivePath(unittest.TestCase):
    def test_env_file(self):
        self.assertTrue(is_sensitive_path(".env"))
        self.assertTrue(is_sensitive_path(".env.local"))
        self.assertTrue(is_sensitive_path("/app/.env.production"))

    def test_key_files(self):
        self.assertTrue(is_sensitive_path("server.key"))
        self.assertTrue(is_sensitive_path("cert.pem"))
        self.assertTrue(is_sensitive_path("/home/user/.ssh/id_rsa"))
        self.assertTrue(is_sensitive_path("id_ed25519"))

    def test_credential_files(self):
        self.assertTrue(is_sensitive_path("credentials.json"))
        self.assertTrue(is_sensitive_path(".credentials.json"))
        self.assertTrue(is_sensitive_path("service.account.json"))
        self.assertTrue(is_sensitive_path(".npmrc"))
        self.assertTrue(is_sensitive_path(".pypirc"))
        self.assertTrue(is_sensitive_path(".pgpass"))

    def test_additional_sensitive_files(self):
        self.assertTrue(is_sensitive_path(".netrc"))
        self.assertTrue(is_sensitive_path(".my.cnf"))
        self.assertTrue(is_sensitive_path("keystore.jks"))
        self.assertTrue(is_sensitive_path("cert.p12"))
        self.assertTrue(is_sensitive_path("cert.pfx"))
        self.assertTrue(is_sensitive_path("app.keystore"))
        self.assertTrue(is_sensitive_path(".secret"))

    def test_normal_files(self):
        self.assertFalse(is_sensitive_path("src/auth/tokens.ts"))
        self.assertFalse(is_sensitive_path("README.md"))
        self.assertFalse(is_sensitive_path("package.json"))
        self.assertFalse(is_sensitive_path("environment.ts"))
        self.assertFalse(is_sensitive_path("src/components/KeyboardShortcuts.tsx"))
        self.assertFalse(is_sensitive_path("docs/secrets-management.md"))


class TestRedactSecrets(unittest.TestCase):
    def test_api_keys(self):
        result = redact_secrets("key is sk-abc123def456ghi789jkl012mno345pqr678")
        self.assertNotIn("sk-abc", result)
        self.assertIn("[REDACTED]", result)

    def test_github_tokens(self):
        result = redact_secrets("token: ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef12")
        self.assertNotIn("ghp_", result)
        self.assertIn("[REDACTED]", result)

    def test_connection_strings(self):
        result = redact_secrets("postgres://admin:s3cret@db.example.com:5432/mydb")
        self.assertNotIn("s3cret", result)
        self.assertIn("[REDACTED]", result)

    def test_password_assignments(self):
        result = redact_secrets("PASSWORD=mysecretpass123")
        self.assertNotIn("mysecretpass", result)
        self.assertIn("[REDACTED]", result)

    def test_aws_keys(self):
        result = redact_secrets("AKIAIOSFODNN7EXAMPLE")
        self.assertNotIn("AKIAIOSFODNN7", result)
        self.assertIn("[REDACTED]", result)

    def test_normal_text_unchanged(self):
        text = "Fix the auth bug in src/auth/tokens.ts"
        self.assertEqual(redact_secrets(text), text)

    def test_empty_string(self):
        self.assertEqual(redact_secrets(""), "")

    def test_bearer_token_in_curl(self):
        result = redact_secrets(
            'curl -H "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc.def"'
        )
        self.assertNotIn("eyJhbG", result)
        self.assertIn("[REDACTED]", result)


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


# ── is_human_prompt ─────────────────────────────────────────────


class TestIsHumanPrompt(unittest.TestCase):
    def test_string_content(self):
        self.assertTrue(is_human_prompt({"role": "user", "content": "Fix the bug"}))

    def test_text_blocks(self):
        msg = {"role": "user", "content": [{"type": "text", "text": "Fix the bug"}]}
        self.assertTrue(is_human_prompt(msg))

    def test_tool_result_not_human(self):
        msg = {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "x", "content": "output"}
            ],
        }
        self.assertFalse(is_human_prompt(msg))

    def test_empty_content(self):
        self.assertFalse(is_human_prompt({"role": "user", "content": ""}))
        self.assertFalse(is_human_prompt({"role": "user", "content": []}))
        self.assertFalse(is_human_prompt({}))

    def test_assistant_not_human(self):
        self.assertFalse(
            is_human_prompt({"role": "assistant", "content": "I'll fix it"})
        )

    def test_type_field_fallback(self):
        self.assertTrue(is_human_prompt({"type": "user", "content": "Hi"}))

    def test_mixed_text_and_tool_result(self):
        msg = {
            "role": "user",
            "content": [
                {"type": "tool_result", "content": "output"},
                {"type": "text", "text": "some text"},
            ],
        }
        self.assertFalse(is_human_prompt(msg))


# ── extract_tool_result_excerpt ─────────────────────────────────


class TestExtractToolResultExcerpt(unittest.TestCase):
    def test_from_tool_use_result_field(self):
        msg = {"toolUseResult": {"stdout": "Tests: 62 passed\n0 failures"}}
        self.assertEqual(extract_tool_result_excerpt(msg), "Tests: 62 passed")

    def test_from_content_block(self):
        msg = {
            "content": [
                {"type": "tool_result", "content": "3 files changed, 10 insertions"}
            ]
        }
        self.assertEqual(
            extract_tool_result_excerpt(msg), "3 files changed, 10 insertions"
        )

    def test_long_output_truncated(self):
        msg = {"toolUseResult": {"stdout": "x" * 100}}
        result = extract_tool_result_excerpt(msg)
        self.assertLessEqual(len(result), 83)
        self.assertTrue(result.endswith("..."))

    def test_empty_output(self):
        msg = {"toolUseResult": {"stdout": ""}}
        self.assertEqual(extract_tool_result_excerpt(msg), "")

    def test_no_tool_result(self):
        self.assertEqual(extract_tool_result_excerpt({}), "")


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
        self.assertLessEqual(len(result), 75)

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

    def test_tool_result_skipped(self):
        self.assertIsNone(summarize_tool({"name": "tool_result", "input": {}}))

    def test_task_create_skipped(self):
        self.assertIsNone(summarize_tool({"name": "TaskCreate", "input": {}}))

    def test_task_update_skipped(self):
        self.assertIsNone(summarize_tool({"name": "TaskUpdate", "input": {}}))

    def test_ask_user_question_skipped(self):
        self.assertIsNone(summarize_tool({"name": "AskUserQuestion", "input": {}}))

    def test_unknown_tool(self):
        block = {"name": "FutureTool", "input": {}}
        self.assertEqual(summarize_tool(block), "[FutureTool]")

    def test_missing_name(self):
        block = {"input": {}}
        self.assertEqual(summarize_tool(block), "[?]")

    # Tool result excerpts
    def test_bash_with_result_excerpt(self):
        block = {"name": "Bash", "input": {"command": "npm test"}}
        result = summarize_tool(block, pending_result="Tests: 62 passed")
        self.assertEqual(result, "[$ npm test] → Tests: 62 passed")

    def test_read_with_result_excerpt(self):
        block = {"name": "Read", "input": {"file_path": "/foo.py"}}
        result = summarize_tool(block, pending_result="142 lines")
        self.assertEqual(result, "[Read /foo.py] → 142 lines")

    def test_skipped_tool_ignores_excerpt(self):
        result = summarize_tool(
            {"name": "TaskCreate", "input": {}}, pending_result="created"
        )
        self.assertIsNone(result)


# ── format_session ──────────────────────────────────────────────


def _msg(role, content, timestamp=None):
    """Helper: build a JSONL line (flat format)."""
    msg = {"role": role, "content": content}
    if timestamp is not None:
        msg["timestamp"] = timestamp
    return json.dumps(msg)


def _envelope(typ, content, timestamp=None, **extra):
    """Helper: build a JSONL line in Claude Code's nested envelope format."""
    msg = {"type": typ, "message": {"role": typ, "content": content}}
    if timestamp is not None:
        msg["timestamp"] = timestamp
    msg.update(extra)
    return json.dumps(msg)


class TestFormatSession(unittest.TestCase):
    def test_simple_conversation(self):
        lines = [
            _msg("user", "Fix the bug"),
            _msg("assistant", "I'll look into it"),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("Fix the bug", result)
        self.assertIn("I'll look into it", result)

    def test_timestamp_filtering(self):
        lines = [
            _msg("user", "Old message", timestamp=100),
            _msg("user", "New message", timestamp=300),
        ]
        result = format_session(lines, since=200, max_bytes=20480)
        self.assertNotIn("Old message", result)
        self.assertIn("New message", result)

    def test_messages_with_zero_timestamp_pass_filter(self):
        lines = [_msg("user", "No timestamp")]
        result = format_session(lines, since=200, max_bytes=20480)
        self.assertIn("No timestamp", result)

    def test_empty_input(self):
        self.assertEqual(format_session([], since=0, max_bytes=20480), "empty")

    def test_only_filtered_messages(self):
        # No trigger prompt to look back to either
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

    # ── Nested envelope format ──────────────────────────────────

    def test_nested_message_envelope(self):
        lines = [
            _envelope("user", "Fix the auth bug", timestamp="2026-03-29T17:00:00Z"),
            _envelope(
                "assistant",
                [
                    {"type": "text", "text": "Looking into it"},
                    {
                        "type": "tool_use",
                        "name": "Read",
                        "input": {"file_path": "/src/auth.ts"},
                    },
                ],
                timestamp="2026-03-29T17:00:05Z",
            ),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("Fix the auth bug", result)
        self.assertIn("Looking into it", result)
        self.assertIn("[Read /src/auth.ts]", result)

    def test_nested_envelope_timestamp_filtering(self):
        lines = [
            _envelope("user", "Old message", timestamp="2026-03-29T17:00:00Z"),
            _envelope("user", "New message", timestamp="2026-03-29T18:00:00Z"),
        ]
        cutoff = datetime(2026, 3, 29, 17, 30, tzinfo=timezone.utc).timestamp()
        result = format_session(lines, since=cutoff, max_bytes=20480)
        self.assertNotIn("Old message", result)
        self.assertIn("New message", result)

    # ── Tool result filtering ───────────────────────────────────

    def test_tool_result_user_messages_skipped(self):
        """User messages that are tool results should not appear as human prompts."""
        lines = [
            _envelope("user", "Fix the bug", timestamp="2026-03-29T17:00:00Z"),
            json.dumps(
                {
                    "type": "user",
                    "timestamp": "2026-03-29T17:00:10Z",
                    "message": {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": "abc",
                                "content": "command output here",
                            }
                        ],
                    },
                }
            ),
            _envelope(
                "assistant", "Done fixing", timestamp="2026-03-29T17:00:15Z"
            ),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("Fix the bug", result)
        self.assertIn("Done fixing", result)
        self.assertNotIn("command output here", result)

    # ── Trigger prompt lookback ─────────────────────────────────

    def test_trigger_prompt_included_before_since(self):
        """The most recent human prompt before --since should be included."""
        lines = [
            _msg("user", "Earlier prompt", timestamp=50),
            _msg("user", "Triggering prompt", timestamp=150),
            _msg("assistant", "Working on it", timestamp=250),
        ]
        result = format_session(lines, since=200, max_bytes=20480)
        self.assertIn("Triggering prompt", result)
        self.assertIn("Working on it", result)
        self.assertNotIn("Earlier prompt", result)

    def test_trigger_lookback_skips_tool_results(self):
        """Lookback should find human prompts, not tool results."""
        lines = [
            _msg("user", "Human prompt", timestamp=50),
            json.dumps(
                {
                    "role": "user",
                    "timestamp": 150,
                    "content": [
                        {"type": "tool_result", "content": "tool output"}
                    ],
                }
            ),
            _msg("assistant", "Response after since", timestamp=250),
        ]
        result = format_session(lines, since=200, max_bytes=20480)
        self.assertIn("Human prompt", result)
        self.assertNotIn("tool output", result)

    def test_no_trigger_prompt_when_since_zero(self):
        """Lookback is only active when --since > 0."""
        lines = [
            _msg("user", "Only message", timestamp=100),
            _msg("assistant", "Response", timestamp=200),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("Only message", result)

    # ── Timestamps in output ────────────────────────────────────

    def test_timestamps_shown_in_output(self):
        lines = [
            _msg("user", "Hello", timestamp="2026-03-29T17:00:00Z"),
            _msg("assistant", "Hi there", timestamp="2026-03-29T17:00:30Z"),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("17:00", result)
        self.assertIn("+0:00", result)
        self.assertIn("+0:30", result)

    def test_no_timestamps_when_missing(self):
        lines = [_msg("user", "Hello"), _msg("assistant", "Hi")]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("Hello", result)
        self.assertIn("Hi", result)

    def test_full_output_format_with_emojis_and_timestamps(self):
        """Verify the complete output format: emoji + timestamp + text."""
        lines = [
            _msg("user", "Fix the bug", timestamp="2026-03-29T17:00:00Z"),
            _msg("assistant", "On it", timestamp="2026-03-29T17:00:30Z"),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        # User line: emoji + wall clock + relative + text
        self.assertRegex(result, r"👤 17:00 \(\+0:00\)\s+Fix the bug")
        # Assistant line: emoji + wall clock + relative + text
        self.assertRegex(result, r"🤖 17:00 \(\+0:30\)\s+On it")

    # ── Tool result excerpts ────────────────────────────────────

    def test_tool_result_excerpt_in_output(self):
        """Tool use should show brief output excerpt when available."""
        tool_use_id = "toolu_abc123"
        lines = [
            json.dumps(
                {
                    "role": "assistant",
                    "timestamp": 100,
                    "content": [
                        {"type": "text", "text": "Running tests"},
                        {
                            "type": "tool_use",
                            "id": tool_use_id,
                            "name": "Bash",
                            "input": {"command": "npm test"},
                        },
                    ],
                }
            ),
            json.dumps(
                {
                    "role": "user",
                    "timestamp": 101,
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": tool_use_id,
                            "content": "Tests: 62 passed, 0 failed",
                        }
                    ],
                    "toolUseResult": {
                        "stdout": "Tests: 62 passed, 0 failed",
                    },
                }
            ),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("[$ npm test] → Tests: 62 passed, 0 failed", result)


    # ── Redaction in output ───────────────────────────────────────

    def test_sensitive_file_read_redacted(self):
        msg = json.dumps(
            {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "Checking config"},
                    {
                        "type": "tool_use",
                        "id": "t1",
                        "name": "Read",
                        "input": {"file_path": "/app/.env"},
                    },
                ],
            }
        )
        result = format_session([msg], since=0, max_bytes=20480)
        self.assertIn("[Read /app/.env] → [contents redacted]", result)

    def test_secret_in_user_prompt_redacted(self):
        lines = [
            _msg(
                "user",
                "Use this key: sk-abc123def456ghi789jkl012mno345pqr678",
            )
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertNotIn("sk-abc", result)
        self.assertIn("[REDACTED]", result)

    def test_connection_string_in_bash_redacted(self):
        msg = json.dumps(
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "t1",
                        "name": "Bash",
                        "input": {
                            "command": "psql postgres://admin:pass123@db:5432/app"
                        },
                    }
                ],
            }
        )
        result = format_session([msg], since=0, max_bytes=20480)
        self.assertNotIn("pass123", result)
        self.assertIn("[REDACTED]", result)

    def test_secret_in_tool_output_redacted(self):
        tool_id = "t_secret"
        lines = [
            json.dumps(
                {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "id": tool_id,
                            "name": "Bash",
                            "input": {"command": "cat .env"},
                        }
                    ],
                }
            ),
            json.dumps(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": tool_id,
                            "content": "SECRET_KEY=abc123def456",
                        }
                    ],
                    "toolUseResult": {"stdout": "SECRET_KEY=abc123def456"},
                }
            ),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertNotIn("abc123def456", result)
        self.assertIn("[REDACTED]", result)

    def test_normal_output_not_redacted(self):
        tool_id = "t_safe"
        lines = [
            json.dumps(
                {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "id": tool_id,
                            "name": "Bash",
                            "input": {"command": "git status"},
                        }
                    ],
                }
            ),
            json.dumps(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": tool_id,
                            "content": "On branch main",
                        }
                    ],
                    "toolUseResult": {"stdout": "On branch main"},
                }
            ),
        ]
        result = format_session(lines, since=0, max_bytes=20480)
        self.assertIn("On branch main", result)
        self.assertNotIn("[REDACTED]", result)


if __name__ == "__main__":
    unittest.main()
