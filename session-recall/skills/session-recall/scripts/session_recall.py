#!/usr/bin/env python3
"""Search past coding-agent sessions (Claude Code, Codex) by what was said in them.

Reads the JSONL transcripts the harnesses already write, keeps the
conversational text (what was said, which tools were called and with what
input, the start of each tool result) and loads it into one SQLite file with
a full-text index. Standard library only; nothing leaves the machine.

    session_recall.py search "words to find" [--project P] [--since D] [--until D]
    session_recall.py show SESSION --seq N [--context K]
    session_recall.py sql "SELECT ..."
    session_recall.py stats
    session_recall.py refresh [--full]

`search`, `show`, `sql` and `stats` bring the index up to date first, unless it
was refreshed in the last few minutes (`--max-age`) or `--no-refresh` is given.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, Dict, Iterable, Iterator, List, Optional, Tuple

try:  # not on Windows; there SQLite's own locking is what is left
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment]

try:  # Python 3.14 and later
    from compression import zstd as _zstd
except ImportError:  # older Python: fall back to the zstd command, if installed
    _zstd = None

# Tool output is most of a transcript's bulk and mostly noise for recall, so
# only its start is kept. Tool input (the command, the file path) is the part
# that answers "which session did X", so it gets more room.
TOOL_RESULT_LIMIT = 2_000
TOOL_INPUT_LIMIT = 4_000
PROSE_LIMIT = 100_000

# Cheap substring test before json.loads: request-metadata lines can be
# hundreds of megabytes and never carry conversation.
CLAUDE_WANTED_MARKERS = ('"type":"user"', '"type":"assistant"', '"type":"custom-title"')

DEFAULT_MAX_AGE_SECONDS = 300
# Below this many changed files a process pool costs more than it saves.
INLINE_PARSE_LIMIT = 4

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    session_pk INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL,
    parent_session_id TEXT,
    source TEXT NOT NULL,
    is_subagent INTEGER NOT NULL,
    path TEXT NOT NULL UNIQUE,
    project TEXT,
    cwd TEXT,
    title TEXT,
    first_ts TEXT,
    last_ts TEXT,
    message_count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    session_pk INTEGER NOT NULL REFERENCES sessions(session_pk),
    seq INTEGER NOT NULL,
    ts TEXT,
    role TEXT NOT NULL,
    tool TEXT,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_by_session ON messages(session_pk, seq);
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    text, content='messages', content_rowid='id', tokenize='porter unicode61'
);
"""


class ZstdUnavailable(Exception):
    """A compressed transcript cannot be read: no zstd support on this machine."""


@dataclass
class Message:
    seq: int
    ts: Optional[str]
    role: str  # user | assistant | tool_use | tool_result | summary
    tool: Optional[str]
    text: str


@dataclass
class ParsedSession:
    path: str
    size: int
    mtime_ns: int
    source: str  # claude | codex
    session_id: str
    parent_session_id: Optional[str]
    is_subagent: bool
    project: Optional[str]
    cwd: Optional[str] = None
    title: Optional[str] = None
    messages: List[Message] = field(default_factory=list)


def default_db_path() -> Path:
    override = os.environ.get("SESSION_RECALL_DB")
    if override:
        return Path(override)
    cache = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(cache) / "session-recall" / "index.sqlite"


def default_claude_root() -> Path:
    config = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    return Path(config) / "projects"


def default_codex_root() -> Path:
    home = os.environ.get("CODEX_HOME") or str(Path.home() / ".codex")
    return Path(home) / "sessions"


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + " [cut]"


def _strip_suffix(text: str, suffix: str) -> str:
    return text[: -len(suffix)] if text.endswith(suffix) else text


def _flatten_blocks(content: Any) -> str:
    """Text of a tool result or message body that may be a string or blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts)
    return ""


def zstd_available() -> bool:
    return _zstd is not None or shutil.which("zstd") is not None


def _open_text(path: Path) -> IO[str]:
    if path.suffix != ".zst":
        return open(path, encoding="utf-8", errors="replace")
    if _zstd is not None:
        return _zstd.open(path, "rt", encoding="utf-8", errors="replace")
    zstd_command = shutil.which("zstd")
    if zstd_command is None:
        raise ZstdUnavailable(str(path))
    completed = subprocess.run([zstd_command, "-dc", str(path)], capture_output=True, check=True)
    return io.StringIO(completed.stdout.decode("utf-8", errors="replace"))


def _iter_json_lines(path: Path, markers: Optional[Tuple[str, ...]]) -> Iterator[Dict[str, Any]]:
    with _open_text(path) as handle:
        for line in handle:
            if markers is not None and not any(marker in line for marker in markers):
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue  # a torn last line from a killed session is normal
            if isinstance(record, dict):
                yield record


def parse_claude_file(path: Path, root: Path) -> ParsedSession:
    stat = path.stat()
    relative = path.relative_to(root)
    # Subagent transcripts sit under <session>/subagents/, workflow ones a few levels deeper.
    folders = relative.parts[:-1]
    is_subagent = "subagents" in folders
    parsed = ParsedSession(
        path=str(path),
        size=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        source="claude",
        session_id=path.stem,
        parent_session_id=folders[folders.index("subagents") - 1] if is_subagent else None,
        is_subagent=is_subagent,
        project=relative.parts[0] if len(relative.parts) > 1 else None,
    )

    def add(ts: Optional[str], role: str, tool: Optional[str], text: str, limit: int) -> None:
        if text.strip():
            parsed.messages.append(Message(len(parsed.messages), ts, role, tool, _clip(text, limit)))

    for record in _iter_json_lines(path, CLAUDE_WANTED_MARKERS):
        kind = record.get("type")
        if kind == "custom-title":
            title = record.get("customTitle")
            if isinstance(title, str):
                parsed.title = title
            continue
        if kind not in ("user", "assistant") or record.get("isMeta"):
            continue
        if parsed.cwd is None and isinstance(record.get("cwd"), str):
            parsed.cwd = record["cwd"]
        ts = record.get("timestamp") if isinstance(record.get("timestamp"), str) else None
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if kind == "user":
            prose_role = "summary" if record.get("isCompactSummary") else "user"
            if isinstance(content, str):
                add(ts, prose_role, None, content, PROSE_LIMIT)
            elif isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text":
                        add(ts, prose_role, None, str(block.get("text", "")), PROSE_LIMIT)
                    elif block.get("type") == "tool_result":
                        add(ts, "tool_result", None, _flatten_blocks(block.get("content")), TOOL_RESULT_LIMIT)
        elif isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text":
                    add(ts, "assistant", None, str(block.get("text", "")), PROSE_LIMIT)
                elif block.get("type") == "tool_use":
                    tool_input = json.dumps(block.get("input", {}), ensure_ascii=False)
                    add(ts, "tool_use", str(block.get("name", "")), tool_input, TOOL_INPUT_LIMIT)
    return parsed


def parse_codex_file(path: Path, root: Path) -> ParsedSession:
    stat = path.stat()
    parsed = ParsedSession(
        path=str(path),
        size=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        source="codex",
        session_id=_strip_suffix(_strip_suffix(path.name, ".zst"), ".jsonl"),
        parent_session_id=None,
        is_subagent=False,
        project=None,
    )
    seen_user_text = set()

    def add(ts: Optional[str], role: str, tool: Optional[str], text: str, limit: int) -> None:
        if text.strip():
            parsed.messages.append(Message(len(parsed.messages), ts, role, tool, _clip(text, limit)))

    for record in _iter_json_lines(path, None):
        payload = record.get("payload")
        if not isinstance(payload, dict):
            continue
        ts = record.get("timestamp") if isinstance(record.get("timestamp"), str) else None
        kind = record.get("type")
        if kind == "session_meta":
            if isinstance(payload.get("session_id"), str):
                parsed.session_id = payload["session_id"]
            if isinstance(payload.get("cwd"), str):
                parsed.cwd = payload["cwd"]
                parsed.project = payload["cwd"]
            continue
        if kind == "turn_context" and isinstance(payload.get("cwd"), str):
            parsed.cwd = payload["cwd"]
            parsed.project = payload["cwd"]
            continue
        if kind == "event_msg":
            # What the person typed arrives as a completed UserMessage item; the
            # response_item user records mostly carry text the harness injected.
            item = payload.get("item")
            if payload.get("type") == "item_completed" and isinstance(item, dict) and item.get("type") == "UserMessage":
                typed = _flatten_blocks(item.get("content"))
                if typed not in seen_user_text:
                    seen_user_text.add(typed)
                    add(ts, "user", None, typed, PROSE_LIMIT)
            continue
        if kind != "response_item":
            continue
        item_type = str(payload.get("type", ""))
        if item_type == "message":
            role = payload.get("role")
            text = _flatten_blocks(payload.get("content"))
            if role == "user" and text not in seen_user_text:
                seen_user_text.add(text)
                add(ts, "user", None, text, PROSE_LIMIT)
            elif role == "assistant":
                add(ts, "assistant", None, text, PROSE_LIMIT)
        elif item_type.endswith("_call"):
            raw_input = payload.get("input", payload.get("arguments", ""))
            text = raw_input if isinstance(raw_input, str) else json.dumps(raw_input, ensure_ascii=False)
            add(ts, "tool_use", str(payload.get("name") or item_type), text, TOOL_INPUT_LIMIT)
        elif item_type.endswith("_call_output"):
            output = payload.get("output")
            text = output if isinstance(output, str) else _flatten_blocks(output)
            add(ts, "tool_result", None, text, TOOL_RESULT_LIMIT)
    return parsed


def _parse_job(job: Tuple[str, str, str]) -> ParsedSession:
    source, path, root = job
    parser = parse_claude_file if source == "claude" else parse_codex_file
    return parser(Path(path), Path(root))


def discover(claude_root: Optional[Path], codex_root: Optional[Path]) -> List[Tuple[str, str, str]]:
    jobs: List[Tuple[str, str, str]] = []
    if claude_root is not None and claude_root.is_dir():
        jobs += [("claude", str(p), str(claude_root)) for p in claude_root.rglob("*.jsonl")]
    if codex_root is not None and codex_root.is_dir():
        for pattern in ("rollout-*.jsonl", "rollout-*.jsonl.zst"):
            jobs += [("codex", str(p), str(codex_root)) for p in codex_root.rglob(pattern)]
    return jobs


def connect(db_path: Path, read_only: bool = False) -> sqlite3.Connection:
    if read_only:
        connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    else:
        # The index holds transcript text, which can include anything typed or
        # printed in a session: keep it readable by its owner only.
        db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fresh = not db_path.exists()
        connection = sqlite3.connect(str(db_path), timeout=30)
        if fresh:
            os.chmod(str(db_path), 0o600)
        connection.executescript(SCHEMA)
    connection.row_factory = sqlite3.Row
    return connection


def _delete_session_rows(connection: sqlite3.Connection, path: str) -> None:
    old = connection.execute("SELECT session_pk FROM sessions WHERE path = ?", (path,)).fetchone()
    if old is not None:
        connection.execute(
            "INSERT INTO messages_fts(messages_fts, rowid, text) "
            "SELECT 'delete', id, text FROM messages WHERE session_pk = ?",
            (old["session_pk"],),
        )
        connection.execute("DELETE FROM messages WHERE session_pk = ?", (old["session_pk"],))
        connection.execute("DELETE FROM sessions WHERE session_pk = ?", (old["session_pk"],))
    connection.execute("DELETE FROM files WHERE path = ?", (path,))


def store(connection: sqlite3.Connection, parsed: ParsedSession) -> None:
    """Replace one file's rows in a single transaction, so a kill loses nothing."""
    with connection:
        _delete_session_rows(connection, parsed.path)
        timestamps = [m.ts for m in parsed.messages if m.ts]
        cursor = connection.execute(
            "INSERT INTO sessions (session_id, parent_session_id, source, is_subagent, path, project, cwd,"
            " title, first_ts, last_ts, message_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                parsed.session_id,
                parsed.parent_session_id,
                parsed.source,
                int(parsed.is_subagent),
                parsed.path,
                parsed.project,
                parsed.cwd,
                parsed.title,
                min(timestamps) if timestamps else None,
                max(timestamps) if timestamps else None,
                len(parsed.messages),
            ),
        )
        session_pk = cursor.lastrowid
        connection.executemany(
            "INSERT INTO messages (session_pk, seq, ts, role, tool, text) VALUES (?, ?, ?, ?, ?, ?)",
            ((session_pk, m.seq, m.ts, m.role, m.tool, m.text) for m in parsed.messages),
        )
        connection.execute(
            "INSERT INTO messages_fts(rowid, text) SELECT id, text FROM messages WHERE session_pk = ?",
            (session_pk,),
        )
        connection.execute(
            "INSERT INTO files (path, size, mtime_ns) VALUES (?, ?, ?)",
            (parsed.path, parsed.size, parsed.mtime_ns),
        )


def build(
    db_path: Path,
    claude_root: Optional[Path],
    codex_root: Optional[Path],
    workers: int,
    full: bool = False,
) -> Dict[str, int]:
    """Index every transcript that is new or changed, and drop the ones that are gone.

    Returns counts. `skipped_locked` is 1 when another process was already
    refreshing this index; nothing is changed in that case.
    """
    counts = {
        "files_indexed": 0,
        "files_unchanged": 0,
        "files_removed": 0,
        "files_failed": 0,
        "files_skipped_no_zstd": 0,
        "messages": 0,
        "skipped_locked": 0,
    }
    db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(str(db_path) + ".lock", "w") as lock:
        if fcntl is not None:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                counts["skipped_locked"] = 1
                return counts
        connection = connect(db_path)
        connection.execute("PRAGMA journal_mode = WAL")
        known = {row["path"]: (row["size"], row["mtime_ns"]) for row in connection.execute("SELECT * FROM files")}
        can_read_zstd = zstd_available()
        jobs = []
        seen_paths = set()
        for job in discover(claude_root, codex_root):
            path = job[1]
            seen_paths.add(path)
            if path.endswith(".zst") and not can_read_zstd:
                counts["files_skipped_no_zstd"] += 1
                continue
            try:
                stat = os.stat(path)
            except FileNotFoundError:  # removed between listing and reading
                seen_paths.discard(path)
                continue
            if not full and known.get(path) == (stat.st_size, stat.st_mtime_ns):
                counts["files_unchanged"] += 1
            else:
                jobs.append((stat.st_size, job))
        jobs.sort(reverse=True)  # largest first, so the long files do not all land at the end

        # A transcript that is gone (retention cleanup, or a Codex rollout that
        # was compressed and now has a new name) must not linger in the index.
        with connection:
            for path in set(known) - seen_paths:
                _delete_session_rows(connection, path)
                counts["files_removed"] += 1

        started = time.monotonic()

        stored_paths = set()

        def keep(parsed: ParsedSession) -> None:
            store(connection, parsed)
            stored_paths.add(parsed.path)
            counts["files_indexed"] += 1
            counts["messages"] += len(parsed.messages)
            if counts["files_indexed"] % 250 == 0:
                elapsed = time.monotonic() - started
                print(f"{counts['files_indexed']}/{len(jobs)} files, {elapsed:.0f}s", file=sys.stderr, flush=True)

        def failed(error: BaseException) -> None:  # one unreadable file must not stop the build
            counts["files_failed"] += 1
            print(f"failed: {error!r}", file=sys.stderr, flush=True)

        def parse_inline(remaining: Iterable[Tuple[str, str, str]]) -> None:
            for job in remaining:
                try:
                    keep(_parse_job(job))
                except Exception as error:
                    failed(error)

        if len(jobs) <= INLINE_PARSE_LIMIT or workers <= 1:
            parse_inline(job for _, job in jobs)
        else:

            def collect(done: Iterable["Future[ParsedSession]"]) -> None:
                for future in done:
                    try:
                        keep(future.result())
                    except BrokenProcessPool:
                        raise
                    except Exception as error:
                        failed(error)

            # A bounded window keeps parsed-but-unwritten sessions from piling up in memory.
            window = workers * 2
            try:
                with ProcessPoolExecutor(max_workers=workers) as pool:
                    pending = set()
                    for _, job in jobs:
                        pending.add(pool.submit(_parse_job, job))
                        if len(pending) >= window:
                            done, pending = wait(pending, return_when=FIRST_COMPLETED)
                            collect(done)
                    collect(pending)
            except BrokenProcessPool:
                # Worker processes could not start or died (low memory, a sandbox
                # that forbids them): finish in this process, slower but complete.
                print("note: parallel indexing failed; continuing in one process", file=sys.stderr, flush=True)
                parse_inline(job for _, job in jobs if job[1] not in stored_paths)
        if counts["files_indexed"] > 500:
            connection.execute("INSERT INTO messages_fts(messages_fts) VALUES ('optimize')")
        connection.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('refreshed_at', ?)", (str(time.time()),)
        )
        connection.commit()
        connection.close()
    return counts


def seconds_since_refresh(db_path: Path) -> Optional[float]:
    """None when there is no usable index yet."""
    if not db_path.exists():
        return None
    try:
        connection = connect(db_path, read_only=True)
        row = connection.execute("SELECT value FROM meta WHERE key = 'refreshed_at'").fetchone()
        connection.close()
    except sqlite3.Error:
        return None
    return None if row is None else max(0.0, time.time() - float(row[0]))


def plain_query(text: str, match_all: bool) -> str:
    """Turn free text into an FTS5 query that cannot be a syntax error."""
    terms = re.findall(r"\w+", text)
    joiner = " " if match_all else " OR "
    return joiner.join(f'"{term}"' for term in terms)


def search(
    connection: sqlite3.Connection,
    query: str,
    *,
    raw: bool = False,
    project: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    role: Optional[str] = None,
    include_subagents: bool = True,
    limit: int = 10,
) -> Tuple[str, List[Dict[str, Any]]]:
    """Best hits first. Falls back from all-words to any-word when nothing matches."""
    filters = ["messages_fts MATCH ?"]
    parameters: List[Any] = []
    if project:
        filters.append("(s.project LIKE ? OR s.cwd LIKE ?)")
        parameters += [f"%{project}%", f"%{project}%"]
    if since:
        filters.append("m.ts >= ?")
        parameters.append(since)
    if until:
        filters.append("m.ts < ?")
        parameters.append(until)
    if role:
        filters.append("m.role = ?")
        parameters.append(role)
    if not include_subagents:
        filters.append("s.is_subagent = 0")
    statement = (
        "SELECT s.session_id, s.parent_session_id, s.source, s.project, s.cwd, s.title, s.is_subagent,"
        " m.seq, m.ts, m.role, m.tool,"
        " snippet(messages_fts, 0, '>>', '<<', ' ... ', 40) AS snippet"
        " FROM messages_fts JOIN messages m ON m.id = messages_fts.rowid"
        " JOIN sessions s ON s.session_pk = m.session_pk"
        f" WHERE {' AND '.join(filters)} ORDER BY bm25(messages_fts) LIMIT ?"
    )
    attempts = [("raw", query)] if raw else [("all", plain_query(query, True)), ("any", plain_query(query, False))]
    for mode, fts_query in attempts:
        if not fts_query:
            break
        rows = connection.execute(statement, [fts_query, *parameters, limit]).fetchall()
        if rows:
            return mode, [dict(row) for row in rows]
    return attempts[-1][0], []


def show(connection: sqlite3.Connection, session_id: str, seq: int, context: int) -> List[Dict[str, Any]]:
    """Messages around one hit. The session may be named by the start of its id."""
    rows = connection.execute(
        "SELECT s.session_id, s.project, s.path, m.seq, m.ts, m.role, m.tool, m.text FROM messages m"
        " JOIN sessions s ON s.session_pk = m.session_pk"
        " WHERE (s.session_id = ? OR s.session_id LIKE ? ESCAPE '\\') AND m.seq BETWEEN ? AND ?"
        " ORDER BY s.session_id, m.seq",
        (session_id, _like_prefix(session_id), seq - context, seq + context),
    ).fetchall()
    return [dict(row) for row in rows]


def _like_prefix(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped + "%"


def _print_rows(rows: Iterable[Dict[str, Any]]) -> None:
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", type=Path, default=None, help="index file (default: ~/.cache/session-recall/index.sqlite)")
    parser.add_argument("--claude-root", type=Path, default=None, help="Claude Code projects folder")
    parser.add_argument("--codex-root", type=Path, default=None, help="Codex sessions folder")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    parser.add_argument("--no-refresh", action="store_true", help="search the index as it is")
    parser.add_argument(
        "--max-age",
        type=int,
        default=DEFAULT_MAX_AGE_SECONDS,
        help="refresh first when the index is older than this many seconds (default 300)",
    )


def _refresh_if_stale(arguments: argparse.Namespace, db_path: Path) -> None:
    if arguments.no_refresh:
        return
    age = seconds_since_refresh(db_path)
    if age is not None and age < arguments.max_age:
        return
    if age is None:
        print("building the session index for the first time; this can take a minute", file=sys.stderr, flush=True)
    counts = build(db_path, _claude_root(arguments), _codex_root(arguments), arguments.workers)
    _report_problems(counts)


def _report_problems(counts: Dict[str, int]) -> None:
    if counts["files_skipped_no_zstd"]:
        print(
            f"note: {counts['files_skipped_no_zstd']} compressed Codex sessions were not indexed"
            " (needs Python 3.14 or the zstd command)",
            file=sys.stderr,
        )
    if counts["files_failed"]:
        print(f"note: {counts['files_failed']} transcripts could not be read and were not indexed", file=sys.stderr)


def _claude_root(arguments: argparse.Namespace) -> Path:
    return arguments.claude_root or default_claude_root()


def _codex_root(arguments: argparse.Namespace) -> Path:
    return arguments.codex_root or default_codex_root()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command")

    search_parser = commands.add_parser("search", help="full-text search, best hits first")
    search_parser.add_argument("query")
    search_parser.add_argument("--raw", action="store_true", help="pass the query to FTS5 unchanged")
    search_parser.add_argument("--project", help="part of the project folder or working directory")
    search_parser.add_argument("--since", help="ISO date or timestamp, inclusive")
    search_parser.add_argument("--until", help="ISO date or timestamp, exclusive")
    search_parser.add_argument("--role", choices=["user", "assistant", "tool_use", "tool_result", "summary"])
    search_parser.add_argument("--no-subagents", action="store_true")
    search_parser.add_argument("--limit", type=int, default=10)
    _add_common(search_parser)

    show_parser = commands.add_parser("show", help="print the messages around one hit")
    show_parser.add_argument("session_id", help="a session id, or the start of one")
    show_parser.add_argument("--seq", type=int, required=True)
    show_parser.add_argument("--context", type=int, default=3)
    _add_common(show_parser)

    sql_parser = commands.add_parser("sql", help="one read-only SQL statement")
    sql_parser.add_argument("statement")
    sql_parser.add_argument("--limit", type=int, default=50)
    _add_common(sql_parser)

    stats_parser = commands.add_parser("stats", help="what the index holds")
    _add_common(stats_parser)

    refresh_parser = commands.add_parser("refresh", help="bring the index up to date now")
    refresh_parser.add_argument("--full", action="store_true", help="re-read every transcript")
    _add_common(refresh_parser)

    arguments = parser.parse_args(argv)
    if arguments.command is None:
        parser.print_help()
        return 2
    db_path = arguments.db or default_db_path()

    if arguments.command == "refresh":
        counts = build(db_path, _claude_root(arguments), _codex_root(arguments), arguments.workers, full=arguments.full)
        print(json.dumps(counts))
        _report_problems(counts)
        return 0

    _refresh_if_stale(arguments, db_path)
    if not db_path.exists():
        print(f"no index at {db_path} and nothing to build it from", file=sys.stderr)
        return 1
    connection = connect(db_path, read_only=True)
    if arguments.command == "search":
        mode, rows = search(
            connection,
            arguments.query,
            raw=arguments.raw,
            project=arguments.project,
            since=arguments.since,
            until=arguments.until,
            role=arguments.role,
            include_subagents=not arguments.no_subagents,
            limit=arguments.limit,
        )
        print(json.dumps({"matched": mode, "hits": len(rows)}))
        _print_rows(rows)
    elif arguments.command == "show":
        _print_rows(show(connection, arguments.session_id, arguments.seq, arguments.context))
    elif arguments.command == "sql":
        try:
            cursor = connection.execute(arguments.statement)
        except sqlite3.Error as error:
            print(f"sql error: {error}", file=sys.stderr)
            return 1
        _print_rows(dict(row) for row in cursor.fetchmany(arguments.limit))
    elif arguments.command == "stats":
        summary: Dict[str, Any] = {"index": str(db_path)}
        for table in ("files", "sessions", "messages"):
            summary[table] = connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        span = connection.execute("SELECT min(first_ts), max(last_ts) FROM sessions").fetchone()
        summary["first_message"], summary["last_message"] = span[0], span[1]
        age = seconds_since_refresh(db_path)
        summary["seconds_since_refresh"] = None if age is None else round(age)
        print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
