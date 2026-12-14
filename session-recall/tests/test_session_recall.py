"""Tests for session_recall.py. Fixtures are synthetic; no real transcript text.

    python3 -m unittest session-recall/tests/test_session_recall.py -v
"""

import contextlib
import fcntl
import io
import json
import os
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "skills" / "session-recall" / "scripts" / "session_recall.py"
# On sys.path, not loaded by file location: worker processes import the module by name.
sys.path.insert(0, str(SCRIPT.parent))

import session_recall  # noqa: E402


def workers_can_start():
    """False in a sandbox that forbids starting worker processes."""
    try:
        with ProcessPoolExecutor(max_workers=1, mp_context=session_recall._pool_context()) as pool:
            return pool.submit(int, "1").result(timeout=60) == 1
    except Exception:
        return False


NEEDS_WORKERS = unittest.skipUnless(workers_can_start(), "worker processes cannot start here")


def codex_meta(**payload):
    return {"timestamp": "2026-09-24T09:00:00Z", "type": "session_meta", "payload": payload}


def codex_response_user(text, second=1):
    return {"timestamp": f"2026-09-24T09:00:{second:02d}Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}


def codex_typed(text, second=2):
    return {"timestamp": f"2026-09-24T09:00:{second:02d}Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "UserMessage", "content": [{"type": "text", "text": text}]}}}


def write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [r if isinstance(r, str) else json.dumps(r, separators=(",", ":")) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def claude_user(text, ts="2026-10-01T10:00:00Z", **extra):
    record = {"type": "user", "timestamp": ts, "cwd": "/home/dev/widgets", "message": {"role": "user", "content": text}}
    record.update(extra)
    return record


def claude_assistant(blocks, ts="2026-10-01T10:00:05Z"):
    return {"message": {"role": "assistant", "content": blocks}, "type": "assistant", "timestamp": ts}


CODEX_RECORDS = [
    {"timestamp": "2026-09-22T18:55:46Z", "type": "session_meta", "payload": {"session_id": "cdx-9", "cwd": "/home/dev/sprites"}},
    {"timestamp": "2026-09-22T18:55:47Z", "type": "response_item", "payload": {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "house rules about marmalade"}]}},
    {"timestamp": "2026-09-22T18:55:48Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "draw the jab strip"}]}},
    {"timestamp": "2026-09-22T18:55:49Z", "type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": "convert strip.png -trim out.png"}},
    {"timestamp": "2026-09-22T18:55:50Z", "type": "response_item", "payload": {"type": "custom_tool_call_output", "output": [{"type": "input_text", "text": "Wall time 0.1 seconds"}]}},
    {"timestamp": "2026-09-22T18:55:51Z", "type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "The strip is trimmed."}]}},
    {"timestamp": "2026-09-22T18:55:52Z", "type": "event_msg", "payload": {"type": "token_count"}},
    {"timestamp": "2026-09-22T18:55:53Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "UserMessage", "content": [{"type": "text", "text": "now mirror the strip for the left side"}]}}},
    {"timestamp": "2026-09-22T18:55:54Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "UserMessage", "content": [{"type": "text", "text": "draw the jab strip"}]}}},
    {"timestamp": "2026-09-22T18:55:55Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "AgentMessage", "content": [{"type": "Text", "text": "The strip is trimmed."}]}}},
]


class RecallCase(unittest.TestCase):
    """A throwaway home with two Claude Code sessions, one subagent and one Codex session."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="session-recall-test-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.claude_root = self.tmp / "claude"
        self.codex_root = self.tmp / "codex"
        self.db = self.tmp / "cache" / "index.sqlite"
        write_jsonl(
            self.claude_root / "-home-dev-widgets" / "aaaa-1111.jsonl",
            [
                {"type": "custom-title", "customTitle": "widget-build", "sessionId": "aaaa-1111"},
                claude_user("harness text, not conversation", isMeta=True),
                claude_user("please rename the gizmo exporter to sprocket-export"),
                claude_assistant(
                    [
                        {"type": "thinking", "thinking": "private reasoning about flanges"},
                        {"type": "text", "text": "Renaming the exporter now."},
                        {"type": "tool_use", "name": "Bash", "input": {"command": "git mv gizmo.py sprocket_export.py"}},
                    ]
                ),
                claude_user([{"type": "tool_result", "content": "x" * 5000}], ts="2026-10-01T10:00:09Z"),
                claude_user("Earlier we settled on the teal palette.", isCompactSummary=True),
                {"type": "api-request-blob", "blob": "gizmo " * 50},
                {"type": "some-future-record", "payload": 1},
                '{"type":"user","message":{"content":"torn line',
            ],
        )
        write_jsonl(
            self.claude_root / "-home-dev-widgets" / "aaaa-1111" / "subagents" / "agent-b2.jsonl",
            [claude_user("survey the flange suppliers", ts="2026-10-01T10:01:00Z")],
        )
        write_jsonl(
            self.claude_root / "-home-dev-other" / "cccc-3333.jsonl",
            [claude_user("unrelated chat about turnips", ts="2026-11-15T08:00:00Z", cwd="/home/dev/other")],
        )
        self.codex_file = self.codex_root / "2026" / "09" / "22" / "rollout-2026-09-22T18-55-46-cdx-9.jsonl"
        write_jsonl(self.codex_file, CODEX_RECORDS)

    def build(self, **options):
        return session_recall.build(self.db, self.claude_root, self.codex_root, workers=2, **options)

    def reader(self):
        connection = session_recall.connect(self.db, read_only=True)
        self.addCleanup(connection.close)
        return connection

    def run_cli(self, *arguments):
        out, err = io.StringIO(), io.StringIO()
        argv = [*arguments, "--db", str(self.db), "--claude-root", str(self.claude_root), "--codex-root", str(self.codex_root)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = session_recall.main(argv)
        return code, out.getvalue(), err.getvalue()


class TestParsing(RecallCase):
    def test_claude_parse_keeps_conversation_and_drops_noise(self):
        parsed = session_recall.parse_claude_file(self.claude_root / "-home-dev-widgets" / "aaaa-1111.jsonl", self.claude_root)
        self.assertEqual([m.role for m in parsed.messages], ["user", "assistant", "tool_use", "tool_result", "summary"])
        self.assertEqual([m.seq for m in parsed.messages], [0, 1, 2, 3, 4])
        self.assertEqual(parsed.title, "widget-build")
        self.assertEqual(parsed.project, "-home-dev-widgets")
        self.assertEqual(parsed.cwd, "/home/dev/widgets")
        self.assertEqual(parsed.messages[2].tool, "Bash")
        self.assertIn("git mv gizmo.py", parsed.messages[2].text)
        everything = " ".join(m.text for m in parsed.messages)
        self.assertNotIn("harness text", everything)  # isMeta records are not conversation
        self.assertNotIn("flanges", everything)  # thinking blocks are not indexed
        self.assertNotIn("torn line", everything)

    def test_tool_results_are_cut_to_their_start(self):
        parsed = session_recall.parse_claude_file(self.claude_root / "-home-dev-widgets" / "aaaa-1111.jsonl", self.claude_root)
        result = next(m for m in parsed.messages if m.role == "tool_result")
        self.assertEqual(len(result.text), session_recall.TOOL_RESULT_LIMIT + len(" [cut]"))

    def test_subagent_file_points_at_its_parent(self):
        path = self.claude_root / "-home-dev-widgets" / "aaaa-1111" / "subagents" / "agent-b2.jsonl"
        parsed = session_recall.parse_claude_file(path, self.claude_root)
        self.assertTrue(parsed.is_subagent)
        self.assertEqual(parsed.parent_session_id, "aaaa-1111")
        self.assertEqual(parsed.session_id, "agent-b2")

    def test_workflow_subagent_nested_deeper_still_points_at_its_parent(self):
        path = self.claude_root / "-home-dev-widgets" / "aaaa-1111" / "subagents" / "workflows" / "wf_7" / "agent-c3.jsonl"
        write_jsonl(path, [claude_user("count the rivets")])
        parsed = session_recall.parse_claude_file(path, self.claude_root)
        self.assertTrue(parsed.is_subagent)
        self.assertEqual(parsed.parent_session_id, "aaaa-1111")
        self.assertEqual(parsed.project, "-home-dev-widgets")

    def test_codex_parse_keeps_typed_prompts_once(self):
        parsed = session_recall.parse_codex_file(self.codex_file, self.codex_root)
        self.assertEqual(parsed.session_id, "cdx-9")
        self.assertEqual(parsed.cwd, "/home/dev/sprites")
        # The typed UserMessage item is kept once; a repeat of text already seen and the
        # AgentMessage copy of an assistant reply are not indexed twice.
        self.assertEqual([m.role for m in parsed.messages], ["user", "tool_use", "tool_result", "assistant", "user"])
        self.assertEqual(parsed.messages[-1].text, "now mirror the strip for the left side")
        self.assertEqual(parsed.messages[1].tool, "exec")
        self.assertNotIn("marmalade", " ".join(m.text for m in parsed.messages))  # developer messages are skipped


    def test_codex_prompt_typed_twice_is_two_messages(self):
        def response(text, second):
            return {"timestamp": f"2026-09-23T10:00:{second:02d}Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}

        def event(text, second):
            return {"timestamp": f"2026-09-23T10:00:{second:02d}Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "UserMessage", "content": [{"type": "text", "text": text}]}}}

        orders = {
            "response-first": [response("run the tests again", 1), event("run the tests again", 2), response("run the tests again", 3), event("run the tests again", 4)],
            "event-first": [event("run the tests again", 1), response("run the tests again", 2), event("run the tests again", 3), response("run the tests again", 4)],
            "event-only": [event("run the tests again", 1), event("run the tests again", 3)],
        }
        for name, records in orders.items():
            path = self.codex_root / "2026" / "09" / "23" / f"rollout-{name}.jsonl"
            write_jsonl(path, records)
            parsed = session_recall.parse_codex_file(path, self.codex_root)
            self.assertEqual([m.text for m in parsed.messages], ["run the tests again"] * 2, name)
            self.assertNotEqual(parsed.messages[0].ts, parsed.messages[1].ts, name)

        # An old rollout with no typed-prompt events: both copies are kept as typed.
        legacy = self.codex_root / "2026" / "09" / "23" / "rollout-legacy.jsonl"
        write_jsonl(legacy, [response("run the tests again", 1), response("run the tests again", 2)])
        self.assertEqual([m.role for m in session_recall.parse_codex_file(legacy, self.codex_root).messages], ["user", "user"])

    def test_codex_injected_context_is_not_a_typed_prompt(self):
        environment = "<environment_context>\n  <cwd>/home/dev/sprites</cwd>\n</environment_context>"
        path = self.codex_root / "2026" / "09" / "24" / "rollout-injected.jsonl"
        write_jsonl(path, [
            codex_meta(id="cdx-inj", session_id="cdx-inj", cwd="/home/dev/sprites"),
            codex_response_user(environment, 1),
            codex_response_user("# AGENTS.md instructions for /home/dev/sprites\n\nprefer marmalade", 1),
            codex_response_user("trim the walk cycle", 2),
            codex_typed("trim the walk cycle", 2),
            codex_response_user(environment, 3),
            codex_response_user("trim the walk cycle", 4),
            codex_typed("trim the walk cycle", 4),
        ])
        parsed = session_recall.parse_codex_file(path, self.codex_root)
        self.assertEqual([m.role for m in parsed.messages], ["context", "context", "user", "user"])
        self.assertEqual([m.text for m in parsed.messages if m.role == "user"], ["trim the walk cycle"] * 2)

        self.build()
        typed = session_recall.search(self.reader(), "environment_context cwd", role="user")[1]
        self.assertEqual(typed, [])
        self.assertEqual(len(session_recall.search(self.reader(), "environment_context cwd", role="context")[1]), 1)
        self.assertEqual(len(session_recall.search(self.reader(), "walk cycle", role="user")[1]), 2)

    def test_codex_prompt_with_an_image_is_one_typed_prompt(self):
        path = self.codex_root / "2026" / "09" / "24" / "rollout-image.jsonl"
        write_jsonl(path, [
            {"timestamp": "2026-09-24T09:00:01Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [
                {"type": "input_text", "text": "<image name=[Image #1]>"}, {"type": "input_image", "image_url": "data:..."},
                {"type": "input_text", "text": "</image>"}, {"type": "input_text", "text": "match this palette"}]}},
            {"timestamp": "2026-09-24T09:00:02Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "UserMessage", "content": [
                {"type": "text", "text": "match this palette"}, {"type": "local_image", "path": "/home/dev/p.png"}]}}},
        ])
        parsed = session_recall.parse_codex_file(path, self.codex_root)
        self.assertEqual([(m.role, m.text) for m in parsed.messages], [("user", "match this palette")])

    def test_codex_rollout_without_typed_prompt_events_falls_back_to_the_shape_of_the_text(self):
        path = self.codex_root / "2026" / "09" / "24" / "rollout-old.jsonl"
        write_jsonl(path, [
            codex_response_user("<environment_context>cwd</environment_context>", 1),
            codex_response_user("<user_instructions>be brief</user_instructions>", 1),
            codex_response_user("# AGENTS.md instructions\n\nprefer marmalade", 1),
            codex_response_user("draw the idle pose", 2),
        ])
        parsed = session_recall.parse_codex_file(path, self.codex_root)
        self.assertEqual([m.role for m in parsed.messages], ["context", "context", "context", "user"])

    def test_codex_subagent_has_its_own_id_and_points_at_its_parent(self):
        day = self.codex_root / "2026" / "09" / "24"
        write_jsonl(day / "rollout-2026-09-24T09-00-00-thr-parent.jsonl", [
            codex_meta(id="thr-parent", session_id="thr-parent", source="cli", cwd="/home/dev/sprites"),
            codex_typed("plan the kumquat harvest"),
        ])
        write_jsonl(day / "rollout-2026-09-24T09-01-00-thr-child.jsonl", [
            codex_meta(id="thr-child", session_id="thr-parent", source={"subagent": {"other": "guardian"}}, parent_thread_id="thr-parent", cwd="/home/dev/sprites"),
            codex_typed("check the kumquat ladder"),
        ])
        write_jsonl(day / "rollout-2026-09-24T09-02-00-thr-spawned.jsonl", [
            codex_meta(id="thr-spawned", session_id="thr-parent", source={"subagent": {"thread_spawn": {"parent_thread_id": "thr-parent", "depth": 1}}}),
            codex_typed("count the kumquat crates"),
        ])
        parent, child, spawned = (session_recall.parse_codex_file(path, self.codex_root) for path in sorted(day.glob("rollout-*thr-*.jsonl")))
        self.assertEqual((parent.session_id, parent.is_subagent, parent.parent_session_id), ("thr-parent", False, None))
        self.assertEqual((child.session_id, child.is_subagent, child.parent_session_id), ("thr-child", True, "thr-parent"))
        self.assertEqual((spawned.session_id, spawned.is_subagent, spawned.parent_session_id), ("thr-spawned", True, "thr-parent"))

        self.build()
        everything = session_recall.search(self.reader(), "kumquat")[1]
        self.assertEqual(sorted(h["session_id"] for h in everything), ["thr-child", "thr-parent", "thr-spawned"])
        own = session_recall.search(self.reader(), "kumquat", include_subagents=False)[1]
        self.assertEqual([h["session_id"] for h in own], ["thr-parent"])
        self.assertEqual([r["text"] for r in session_recall.show(self.reader(), "thr-parent", seq=0, context=0)], ["plan the kumquat harvest"])
        self.assertEqual([r["text"] for r in session_recall.show(self.reader(), "thr-child", seq=0, context=0)], ["check the kumquat ladder"])

    def test_codex_rollout_with_only_a_session_id_still_gets_it(self):
        parsed = session_recall.parse_codex_file(self.codex_file, self.codex_root)
        self.assertEqual((parsed.session_id, parsed.is_subagent), ("cdx-9", False))


@unittest.skipUnless(session_recall.zstd_available(), "needs Python 3.14 or the zstd command")
class TestCompressedCodex(RecallCase):
    def compress(self):
        compressed = Path(str(self.codex_file) + ".zst")
        if session_recall._zstd is not None:
            with session_recall._zstd.open(compressed, "wt", encoding="utf-8") as handle:
                handle.write(self.codex_file.read_text(encoding="utf-8"))
        else:
            subprocess.run(["zstd", "-q", str(self.codex_file), "-o", str(compressed)], check=True)
        self.codex_file.unlink()
        return compressed

    def test_compressed_rollout_is_read(self):
        parsed = session_recall.parse_codex_file(self.compress(), self.codex_root)
        self.assertEqual(parsed.session_id, "cdx-9")
        self.assertEqual(len(parsed.messages), 5)

    def test_a_rollout_compressed_after_indexing_is_not_listed_twice(self):
        self.build()
        self.compress()
        counts = self.build()
        self.assertEqual((counts["files_removed"], counts["files_indexed"]), (1, 1))
        rows = self.reader().execute("SELECT path FROM sessions WHERE session_id = 'cdx-9'").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["path"].endswith(".zst"))

    def test_a_rollout_present_both_plain_and_compressed_is_indexed_once(self):
        original = self.codex_file.read_text(encoding="utf-8")
        self.compress()
        self.codex_file.write_text(original, encoding="utf-8")
        self.build()
        rows = self.reader().execute("SELECT path FROM sessions WHERE session_id = 'cdx-9'").fetchall()
        self.assertEqual([Path(r["path"]).name for r in rows], [self.codex_file.name])
        self.assertEqual(len(session_recall.search(self.reader(), "mirror the strip")[1]), 1)

    def test_without_zstd_support_compressed_files_are_counted_not_dropped_silently(self):
        self.compress()
        with mock.patch.object(session_recall, "_zstd", None), mock.patch.object(session_recall.shutil, "which", return_value=None):
            counts = self.build()
        self.assertEqual(counts["files_skipped_no_zstd"], 1)
        self.assertEqual(counts["files_failed"], 0)


class TestSearch(RecallCase):
    def setUp(self):
        super().setUp()
        self.build()

    def test_search_finds_the_session_with_project_and_date(self):
        mode, hits = session_recall.search(self.reader(), "sprocket export")
        self.assertEqual(mode, "all")
        self.assertEqual(hits[0]["session_id"], "aaaa-1111")
        self.assertEqual(hits[0]["project"], "-home-dev-widgets")
        self.assertTrue(hits[0]["ts"].startswith("2026-10-01"))
        self.assertIn(">>", hits[0]["snippet"])

    def test_search_stems_words_and_survives_punctuation(self):
        _, hits = session_recall.search(self.reader(), 'renamed "gizmo.py" -> (exporter)?')
        self.assertTrue(hits)
        self.assertEqual(hits[0]["session_id"], "aaaa-1111")

    def test_search_falls_back_to_any_word(self):
        mode, hits = session_recall.search(self.reader(), "turnips zeppelin")
        self.assertEqual(mode, "any")
        self.assertEqual([h["session_id"] for h in hits], ["cccc-3333"])

    def test_search_with_no_words_returns_nothing(self):
        self.assertEqual(session_recall.search(self.reader(), "?!")[1], [])

    def test_search_filters(self):
        connection = self.reader()
        self.assertEqual(session_recall.search(connection, "flange", include_subagents=False)[1], [])
        self.assertEqual(session_recall.search(connection, "flange")[1][0]["parent_session_id"], "aaaa-1111")
        self.assertEqual(session_recall.search(connection, "turnips", until="2026-11-01")[1], [])
        self.assertNotEqual(session_recall.search(connection, "turnips", since="2026-11-01")[1], [])
        self.assertEqual(session_recall.search(connection, "jab strip", project="sprites")[1][0]["source"], "codex")
        self.assertEqual(session_recall.search(connection, "gizmo", role="tool_use")[1][0]["tool"], "Bash")

    def test_show_returns_neighbouring_messages_and_the_transcript_path(self):
        rows = session_recall.show(self.reader(), "aaaa-1111", seq=1, context=1)
        self.assertEqual([r["seq"] for r in rows], [0, 1, 2])
        self.assertTrue(rows[0]["path"].endswith("aaaa-1111.jsonl"))

    def test_show_accepts_the_start_of_a_session_id(self):
        rows = session_recall.show(self.reader(), "aaaa", seq=0, context=0)
        self.assertEqual([r["session_id"] for r in rows], ["aaaa-1111"])
        self.assertEqual(session_recall.show(self.reader(), "a%", seq=0, context=0), [])  # % is not a wildcard
        self.assertEqual(session_recall.show(self.reader(), "AAAA", seq=0, context=0), [])  # case matters

    def test_show_prefers_the_exact_id_and_refuses_an_ambiguous_start(self):
        write_jsonl(self.claude_root / "-home-dev-widgets" / "aaaa-1111-b.jsonl", [claude_user("a later session about hinges")])
        self.build()
        exact = session_recall.show(self.reader(), "aaaa-1111", seq=0, context=5)
        self.assertEqual({r["session_id"] for r in exact}, {"aaaa-1111"})
        with self.assertRaises(session_recall.AmbiguousSession) as raised:
            session_recall.show(self.reader(), "aaaa", seq=0, context=0)
        self.assertEqual(sorted(c["session_id"] for c in raised.exception.candidates), ["aaaa-1111", "aaaa-1111-b"])
        code, out, err = self.run_cli("show", "aaaa", "--seq", "0", "--no-refresh")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("aaaa-1111-b", err)

    def test_show_never_returns_another_session_when_a_refresh_lands_mid_read(self):
        write_jsonl(self.claude_root / "-home-dev-swap" / "alpha.jsonl", [claude_user("alpha talks about hinges")])
        self.build()
        reader = self.reader()
        real_find = session_recall.find_sessions

        def find_then_refresh(connection, session_id):
            found = real_find(connection, session_id)
            # Another process replaces alpha with beta; beta takes alpha's row number.
            (self.claude_root / "-home-dev-swap" / "alpha.jsonl").unlink()
            write_jsonl(self.claude_root / "-home-dev-swap" / "beta.jsonl", [claude_user("beta talks about gaskets")])
            self.build()
            return found

        with mock.patch.object(session_recall, "find_sessions", find_then_refresh):
            rows = session_recall.show(reader, "alpha", seq=0, context=0)
        self.assertEqual([(r["session_id"], r["text"]) for r in rows], [("alpha", "alpha talks about hinges")])
        self.assertEqual([r["session_id"] for r in session_recall.show(reader, "beta", seq=0, context=0)], ["beta"])
        self.assertEqual(session_recall.show(reader, "alpha", seq=0, context=0), [])

    def test_tool_names_are_searchable(self):
        connection = self.reader()
        by_name = session_recall.search(connection, "Bash", role="tool_use")[1]
        self.assertEqual([(h["tool"], h["session_id"]) for h in by_name], [("Bash", "aaaa-1111")])
        self.assertEqual(len(session_recall.search(connection, "gizmo", role="tool_use")[1]), 1)
        self.assertEqual(len(session_recall.search(connection, "tool:exec", raw=True)[1]), 1)

    def test_tool_names_stay_searchable_and_consistent_across_refreshes(self):
        changed = self.claude_root / "-home-dev-widgets" / "aaaa-1111.jsonl"
        write_jsonl(changed, [claude_assistant([{"type": "tool_use", "name": "Grep", "input": {"pattern": "sprocket"}}])])
        self.build()
        connection = self.reader()
        self.assertEqual(session_recall.search(connection, "Bash", role="tool_use")[1], [])
        self.assertEqual(len(session_recall.search(connection, "Grep", role="tool_use")[1]), 1)
        changed.unlink()
        self.build()
        connection = self.reader()
        self.assertEqual(session_recall.search(connection, "Grep")[1], [])
        writer = sqlite3.connect(str(self.db))
        self.addCleanup(writer.close)
        writer.execute("INSERT INTO messages_fts(messages_fts, rank) VALUES ('integrity-check', 1)")

    def test_sql_reads_and_cannot_write_a_copy_elsewhere(self):
        connection = self.reader()
        self.assertEqual(session_recall.run_sql(connection, "SELECT count(*) AS n FROM sessions", 5), [{"n": 4}])
        matched = session_recall.run_sql(connection, "WITH hits AS (SELECT rowid FROM messages_fts WHERE messages_fts MATCH 'turnips') SELECT count(*) AS n FROM hits", 5)
        self.assertEqual(matched, [{"n": 1}])
        copy = self.tmp / "copy.sqlite"
        for statement in (f"VACUUM INTO '{copy}'", f"ATTACH 'file:{copy}?mode=rwc' AS other", "DELETE FROM sessions", "PRAGMA table_info(sessions)"):
            with self.assertRaises(ValueError, msg=statement):
                session_recall.run_sql(connection, statement, 5)
        for statement in (f"SELECT 1; VACUUM INTO '{copy}'", "SELECT * FROM pragma_database_list"):
            with self.assertRaises((sqlite3.Error, sqlite3.Warning, ValueError), msg=statement):
                session_recall.run_sql(connection, statement, 5)
        self.assertFalse(copy.exists())

    def test_query_connection_is_read_only(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.reader().execute("DELETE FROM messages")


class TestRefresh(RecallCase):
    def test_rebuild_skips_unchanged_files_and_replaces_changed_ones(self):
        self.assertEqual(self.build()["files_indexed"], 4)
        again = self.build()
        self.assertEqual((again["files_indexed"], again["files_unchanged"]), (0, 4))
        write_jsonl(self.claude_root / "-home-dev-other" / "cccc-3333.jsonl", [claude_user("now about parsnips instead", cwd="/home/dev/other")])
        self.assertEqual(self.build()["files_indexed"], 1)
        connection = self.reader()
        self.assertEqual(session_recall.search(connection, "turnips")[1], [])
        self.assertNotEqual(session_recall.search(connection, "parsnips")[1], [])
        self.assertEqual(connection.execute("SELECT count(*) FROM sessions").fetchone()[0], 4)

    def test_full_refresh_re_reads_everything(self):
        self.build()
        self.assertEqual(self.build(full=True)["files_indexed"], 4)

    def test_a_deleted_transcript_leaves_the_index(self):
        self.build()
        (self.claude_root / "-home-dev-other" / "cccc-3333.jsonl").unlink()
        self.assertEqual(self.build()["files_removed"], 1)
        connection = self.reader()
        self.assertEqual(session_recall.search(connection, "turnips")[1], [])
        self.assertEqual(connection.execute("SELECT count(*) FROM files").fetchone()[0], 3)

    @NEEDS_WORKERS
    def test_many_changed_files_go_through_the_process_pool(self):
        for number in range(session_recall.INLINE_PARSE_LIMIT + 3):
            write_jsonl(self.claude_root / "-home-dev-bulk" / f"bulk-{number}.jsonl", [claude_user(f"bulk note {number} about rhubarb")])
        counts = self.build()
        self.assertEqual(counts["files_indexed"], 4 + session_recall.INLINE_PARSE_LIMIT + 3)
        self.assertEqual(len(session_recall.search(self.reader(), "rhubarb", limit=50)[1]), session_recall.INLINE_PARSE_LIMIT + 3)

    def test_a_broken_process_pool_falls_back_to_one_process(self):
        for number in range(session_recall.INLINE_PARSE_LIMIT + 3):
            write_jsonl(self.claude_root / "-home-dev-bulk" / f"bulk-{number}.jsonl", [claude_user(f"bulk note {number} about rhubarb")])

        class NoWorkers:
            def __init__(self, *args, **kwargs):
                raise session_recall.BrokenProcessPool("no worker processes here")

        err = io.StringIO()
        with mock.patch.object(session_recall, "ProcessPoolExecutor", NoWorkers), contextlib.redirect_stderr(err):
            counts = self.build()
        self.assertEqual(counts["files_indexed"], 4 + session_recall.INLINE_PARSE_LIMIT + 3)
        self.assertEqual(counts["files_failed"], 0)
        self.assertIn("continuing in one process", err.getvalue())

    def test_workers_that_cannot_start_fall_back_to_one_process(self):
        for number in range(session_recall.INLINE_PARSE_LIMIT + 3):
            write_jsonl(self.claude_root / "-home-dev-bulk" / f"bulk-{number}.jsonl", [claude_user(f"bulk note {number} about rhubarb")])
        wanted = 4 + session_recall.INLINE_PARSE_LIMIT + 3
        # A sandbox that forbids the worker start-up socket raises PermissionError
        # from submit(); one that forbids processes can raise from the constructor.
        for target, name in ((session_recall.ProcessPoolExecutor, "submit"), (session_recall, "ProcessPoolExecutor")):
            err = io.StringIO()
            with mock.patch.object(target, name, side_effect=PermissionError(13, "Permission denied")), contextlib.redirect_stderr(err):
                counts = self.build(full=True)
            self.assertEqual((counts["files_indexed"], counts["files_failed"]), (wanted, 0), name)
            self.assertIn("continuing in one process", err.getvalue(), name)
        self.assertEqual(len(session_recall.search(self.reader(), "rhubarb", limit=50)[1]), session_recall.INLINE_PARSE_LIMIT + 3)

    def test_an_index_from_an_older_layout_is_rebuilt(self):
        self.db.parent.mkdir(parents=True)
        old = sqlite3.connect(str(self.db))
        old.executescript(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            "CREATE TABLE files (path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL);"
            "CREATE TABLE sessions (session_pk INTEGER PRIMARY KEY, session_id TEXT NOT NULL, path TEXT NOT NULL UNIQUE);"
            "CREATE TABLE messages (id INTEGER PRIMARY KEY, session_pk INTEGER NOT NULL, seq INTEGER NOT NULL, ts TEXT, role TEXT NOT NULL, tool TEXT, text TEXT NOT NULL);"
            "CREATE VIRTUAL TABLE messages_fts USING fts5(text, content='messages', content_rowid='id');"
            "INSERT INTO meta VALUES ('refreshed_at', '99999999999');"
            "INSERT INTO sessions VALUES (1, 'stale', '/gone.jsonl');"
            "INSERT INTO messages VALUES (1, 1, 0, NULL, 'user', NULL, 'zeppelin from the old layout');"
            "INSERT INTO messages_fts(rowid, text) VALUES (1, 'zeppelin from the old layout');"
        )
        old.commit()
        old.close()
        code, out, _ = self.run_cli("search", "Bash", "--role", "tool_use")
        self.assertEqual((code, json.loads(out.splitlines()[0])["hits"]), (0, 1))
        self.assertEqual(session_recall.search(self.reader(), "zeppelin")[1], [])

    def test_a_missing_root_is_not_an_error(self):
        counts = session_recall.build(self.db, self.claude_root, self.tmp / "no-such-folder", workers=1)
        self.assertEqual(counts["files_indexed"], 3)

    def test_a_refresh_already_running_is_skipped_not_waited_for(self):
        self.build()
        with open(str(self.db) + ".lock", "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            counts = self.build()
        self.assertEqual(counts["skipped_locked"], 1)
        self.assertEqual(counts["files_indexed"], 0)

    def test_index_is_readable_by_its_owner_only(self):
        self.build()
        self.assertEqual(stat.S_IMODE(os.stat(str(self.db)).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(str(self.db.parent)).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(str(self.db) + ".lock").st_mode), 0o600)
        for leftover in self.db.parent.glob("index.sqlite-*"):
            self.assertEqual(stat.S_IMODE(os.stat(str(leftover)).st_mode), 0o600, leftover.name)

    def test_an_index_left_readable_by_others_is_tightened_and_its_folder_left_alone(self):
        self.db.parent.mkdir(mode=0o755)
        os.chmod(str(self.db.parent), 0o755)
        for name in (self.db, Path(str(self.db) + ".lock")):
            name.touch()
            os.chmod(str(name), 0o644)
        self.build()
        self.assertEqual(stat.S_IMODE(os.stat(str(self.db)).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(str(self.db) + ".lock").st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(str(self.db.parent)).st_mode), 0o755)

    def test_two_transcript_folders_can_share_one_index(self):
        self.build()
        other_root = self.tmp / "other-claude"
        write_jsonl(other_root / "-home-dev-second" / "eeee-5555.jsonl", [claude_user("a note about quinces")])
        counts = session_recall.build(self.db, other_root, None, workers=1)
        self.assertEqual((counts["files_indexed"], counts["files_removed"]), (1, 0))
        self.assertTrue(session_recall.search(self.reader(), "turnips")[1])
        self.assertTrue(session_recall.search(self.reader(), "quinces")[1])
        # Deleting a transcript under a listed folder still removes it; the other folder's stay.
        (other_root / "-home-dev-second" / "eeee-5555.jsonl").unlink()
        self.assertEqual(session_recall.build(self.db, other_root, None, workers=1)["files_removed"], 1)
        self.assertTrue(session_recall.search(self.reader(), "turnips")[1])

    def test_a_folder_that_is_missing_for_now_keeps_its_sessions(self):
        self.build()
        parked = self.tmp / "claude-parked"
        self.claude_root.rename(parked)
        self.assertEqual(self.build()["files_removed"], 0)
        self.assertTrue(session_recall.search(self.reader(), "turnips")[1])

    def test_an_index_path_with_url_characters_works(self):
        odd = self.tmp / "odd#dir?x%20" / "index.sqlite"
        session_recall.build(odd, self.claude_root, self.codex_root, workers=1)
        connection = session_recall.connect(odd, read_only=True)
        self.addCleanup(connection.close)
        self.assertTrue(session_recall.search(connection, "turnips")[1])
        self.assertIsNotNone(session_recall.seconds_since_refresh(odd))
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir() if p.name.startswith("odd")), ["odd#dir?x%20"])

    def test_workers_do_not_inherit_the_lock(self):
        self.assertNotEqual(session_recall._pool_context().get_start_method(), "fork")

    @NEEDS_WORKERS
    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes")
    def test_killing_a_refresh_releases_the_lock_and_stops_its_workers(self):
        # A named pipe posing as a transcript: the worker that opens it waits
        # for ever, so the refresh is certain to be mid-run when it is killed.
        stuck_root = self.tmp / "stuck-claude"
        for index in range(session_recall.INLINE_PARSE_LIMIT + 1):
            write_jsonl(stuck_root / "-home-dev-stuck" / f"ffff-{index}.jsonl", [claude_user(f"note number {index}")])
        pipe = stuck_root / "-home-dev-stuck" / "pipe.jsonl"
        os.mkfifo(str(pipe))
        lock_path = str(self.db) + ".lock"
        process = subprocess.Popen(
            [sys.executable, str(SCRIPT), "refresh", "--workers", "2", "--db", str(self.db), "--claude-root", str(stuck_root), "--codex-root", str(self.tmp / "none")],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(process.kill)

        def lock_is_free():
            if not os.path.exists(lock_path):
                return True
            with open(lock_path, "r+") as probe:
                try:
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    return False
                return True

        def a_worker_waits_on_the_pipe():
            try:
                os.close(os.open(str(pipe), os.O_WRONLY | os.O_NONBLOCK))
            except OSError:  # nothing has the pipe open for reading
                return False
            return True

        deadline = time.monotonic() + 20
        while lock_is_free() and time.monotonic() < deadline:
            self.assertIsNone(process.poll(), "the refresh ended instead of waiting on the pipe")
            time.sleep(0.02)
        time.sleep(1.5)  # the small files are done and a worker is waiting on the pipe
        self.assertIsNone(process.poll(), "the refresh ended instead of waiting on the pipe")
        process.send_signal(signal.SIGKILL)
        process.wait()

        deadline = time.monotonic() + 10
        while not lock_is_free() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertTrue(lock_is_free(), "the lock is still held after the refresh was killed")
        time.sleep(2.5)  # workers check for their parent once a second
        self.assertFalse(a_worker_waits_on_the_pipe(), "a worker outlived the killed refresh")
        pipe.unlink()
        counts = session_recall.build(self.db, stuck_root, None, workers=1)
        self.assertEqual(counts["skipped_locked"], 0)
        self.assertEqual(counts["files_indexed"] + counts["files_unchanged"], session_recall.INLINE_PARSE_LIMIT + 1)


class TestCommandLine(RecallCase):
    def test_search_builds_the_index_on_first_use(self):
        code, out, err = self.run_cli("search", "teal palette")
        self.assertEqual(code, 0)
        lines = out.strip().splitlines()
        self.assertEqual(json.loads(lines[0]), {"matched": "all", "hits": 1})
        self.assertEqual(json.loads(lines[1])["role"], "summary")
        self.assertIn("first time", err)

    def test_a_fresh_index_is_not_refreshed_again(self):
        self.run_cli("search", "teal")
        write_jsonl(self.claude_root / "-home-dev-new" / "dddd-4444.jsonl", [claude_user("a note about kumquats")])
        _, out, _ = self.run_cli("search", "kumquats")
        self.assertEqual(json.loads(out.splitlines()[0])["hits"], 0)  # index is younger than --max-age
        _, out, _ = self.run_cli("search", "kumquats", "--max-age", "0")
        self.assertEqual(json.loads(out.splitlines()[0])["hits"], 1)

    def test_a_folder_the_index_has_not_seen_is_indexed_though_another_was_just_refreshed(self):
        self.run_cli("search", "teal")
        other_root = self.tmp / "other-claude"
        write_jsonl(other_root / "-home-dev-second" / "eeee-5555.jsonl", [claude_user("a note about quinces")])

        def search_other(*extra):
            out, err = io.StringIO(), io.StringIO()
            argv = ["search", "quinces", "--db", str(self.db), "--claude-root", str(other_root), "--codex-root", str(self.tmp / "none"), *extra]
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                session_recall.main(argv)
            return json.loads(out.getvalue().splitlines()[0])["hits"]

        self.assertEqual(search_other(), 1)
        # Each folder keeps its own age: a new transcript under the second one
        # waits for --max-age like any other, and the first folder is not re-read for it.
        write_jsonl(other_root / "-home-dev-second" / "ffff-6666.jsonl", [claude_user("more about quinces")])
        self.assertEqual(search_other(), 1)
        self.assertEqual(search_other("--max-age", "0"), 2)
        _, out, _ = self.run_cli("search", "teal")
        self.assertEqual(json.loads(out.splitlines()[0])["hits"], 1)

    def test_no_refresh_searches_the_index_as_it_is(self):
        self.run_cli("refresh")
        write_jsonl(self.claude_root / "-home-dev-new" / "dddd-4444.jsonl", [claude_user("a note about kumquats")])
        _, out, _ = self.run_cli("search", "kumquats", "--max-age", "0", "--no-refresh")
        self.assertEqual(json.loads(out.splitlines()[0])["hits"], 0)

    def test_refresh_prints_counts(self):
        code, out, _ = self.run_cli("refresh")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["files_indexed"], 4)

    def test_stats_and_sql(self):
        code, out, _ = self.run_cli("stats")
        summary = json.loads(out)
        self.assertEqual((code, summary["sessions"]), (0, 4))
        self.assertEqual(summary["first_message"], "2026-09-22T18:55:48Z")
        code, out, _ = self.run_cli("sql", "SELECT count(*) AS n FROM sessions WHERE is_subagent = 1")
        self.assertEqual(json.loads(out), {"n": 1})
        code, _, err = self.run_cli("sql", "DELETE FROM sessions")
        self.assertEqual(code, 1)
        self.assertIn("one SELECT statement", err)
        code, out, _ = self.run_cli("sql", "SELECT block FROM messages_fts_data LIMIT 1")
        self.assertEqual(code, 0)
        self.assertRegex(json.loads(out)["block"], r"^<\d+ bytes>$")
        code, _, err = self.run_cli("sql", "SELECT nope FROM sessions")
        self.assertEqual(code, 1)
        self.assertIn("error:", err)

    def test_a_bad_raw_query_is_an_error_message_not_a_traceback(self):
        self.run_cli("refresh")
        code, out, err = self.run_cli("search", "foo AND (", "--raw")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("error:", err)

    def test_a_first_build_by_another_session_is_waited_for(self):
        self.db.parent.mkdir(parents=True)
        held = open(str(self.db) + ".lock", "w")
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX)
        with mock.patch.object(session_recall, "FIRST_BUILD_WAIT_SECONDS", 0.3):
            code, out, err = self.run_cli("search", "teal palette")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("still indexing", err)

        threading.Timer(0.4, lambda: fcntl.flock(held, fcntl.LOCK_UN)).start()
        with mock.patch.object(session_recall, "FIRST_BUILD_WAIT_SECONDS", 10.0):
            code, out, _ = self.run_cli("search", "teal palette")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.splitlines()[0])["hits"], 1)

    def test_a_search_during_a_later_refresh_uses_the_index_and_says_so(self):
        self.run_cli("refresh")
        with open(str(self.db) + ".lock", "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            code, out, err = self.run_cli("search", "teal palette", "--max-age", "0")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.splitlines()[0])["hits"], 1)
        self.assertIn("another session is refreshing", err)

    def test_a_failed_refresh_falls_back_to_the_index_as_it_was(self):
        self.run_cli("refresh")
        with mock.patch.object(session_recall, "build", side_effect=OSError("disk full")):
            code, out, err = self.run_cli("search", "teal palette", "--max-age", "0")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out.splitlines()[0])["hits"], 1)
            self.assertIn("could not be refreshed", err)

    def test_an_index_with_no_tables_is_an_error_message_not_a_traceback(self):
        self.db.parent.mkdir(parents=True)
        self.db.touch()
        code, out, err = self.run_cli("search", "teal", "--no-refresh")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("error:", err)

    def test_script_runs_as_a_program(self):
        completed = subprocess.run(
            [sys.executable, str(SCRIPT), "search", "sprocket", "--db", str(self.db), "--claude-root", str(self.claude_root), "--codex-root", str(self.codex_root)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout.splitlines()[1])["session_id"], "aaaa-1111")


class TestDefaults(unittest.TestCase):
    def test_default_locations_follow_the_environment(self):
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": "/x/cache", "CLAUDE_CONFIG_DIR": "/x/claude", "CODEX_HOME": "/x/codex"}, clear=False):
            os.environ.pop("SESSION_RECALL_DB", None)
            self.assertEqual(session_recall.default_db_path(), Path("/x/cache/session-recall/index.sqlite"))
            self.assertEqual(session_recall.default_claude_root(), Path("/x/claude/projects"))
            self.assertEqual(session_recall.default_codex_root(), Path("/x/codex/sessions"))
        with mock.patch.dict(os.environ, {"SESSION_RECALL_DB": "/y/index.sqlite"}, clear=False):
            self.assertEqual(session_recall.default_db_path(), Path("/y/index.sqlite"))


if __name__ == "__main__":
    unittest.main()
