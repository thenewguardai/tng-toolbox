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
import multiprocessing
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from collections import Counter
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
# How long a search waits for another session's first build of the index.
FIRST_BUILD_WAIT_SECONDS = 180.0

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
    tool, text, content='messages', content_rowid='id', tokenize='porter unicode61'
);
"""
# Raise when the tables or what goes into them change: an index written by
# another layout is emptied and rebuilt at the next refresh.
SCHEMA_VERSION = "2"


class ZstdUnavailable(Exception):
    """A compressed transcript cannot be read: no zstd support on this machine."""


@dataclass
class Message:
    seq: int
    ts: Optional[str]
    role: str  # user | assistant | tool_use | tool_result | summary | context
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
    # What the person typed is a completed UserMessage event. The same text
    # also arrives as a user-role response_item, and so does everything the
    # harness injects in the person's name (environment context, AGENTS.md,
    # plugin lists, a subagent's brief). So a response_item is a typed prompt
    # only when an event confirms it; the rest is kept as "context", where it
    # can be searched without passing for something the person said.
    entries = []  # type: List[List[Any]]  # [ts, role, tool, text, limit]
    unconfirmed = {}  # type: Dict[str, List[int]]  # text -> entries waiting for their event
    events_ahead = Counter()  # type: Counter  # events kept before their response_item copy
    saw_typed_event = False
    saw_meta = False

    for record in _iter_json_lines(path, None):
        payload = record.get("payload")
        if not isinstance(payload, dict):
            continue
        ts = record.get("timestamp") if isinstance(record.get("timestamp"), str) else None
        kind = record.get("type")
        if kind == "session_meta":
            if isinstance(payload.get("cwd"), str):
                parsed.cwd = payload["cwd"]
                parsed.project = payload["cwd"]
            if not saw_meta:  # the file's own header; later ones are copied history
                saw_meta = True
                _apply_codex_identity(parsed, payload)
            continue
        if kind == "turn_context" and isinstance(payload.get("cwd"), str):
            parsed.cwd = payload["cwd"]
            parsed.project = payload["cwd"]
            continue
        if kind == "event_msg":
            item = payload.get("item")
            if payload.get("type") == "item_completed" and isinstance(item, dict) and item.get("type") == "UserMessage":
                saw_typed_event = True
                typed = _codex_prompt_text(item.get("content"))
                waiting = unconfirmed.get(typed)
                if waiting:
                    entries[waiting.pop(0)][1] = "user"
                else:
                    entries.append([ts, "user", None, typed, PROSE_LIMIT])
                    events_ahead[typed] += 1
            continue
        if kind != "response_item":
            continue
        item_type = str(payload.get("type", ""))
        if item_type == "message":
            role = payload.get("role")
            if role == "user":
                text = _codex_prompt_text(payload.get("content"))
                if events_ahead[text] > 0:
                    events_ahead[text] -= 1
                else:
                    unconfirmed.setdefault(text, []).append(len(entries))
                    entries.append([ts, "unconfirmed", None, text, PROSE_LIMIT])
            elif role == "assistant":
                entries.append([ts, "assistant", None, _flatten_blocks(payload.get("content")), PROSE_LIMIT])
        elif item_type.endswith("_call"):
            raw_input = payload.get("input", payload.get("arguments", ""))
            text = raw_input if isinstance(raw_input, str) else json.dumps(raw_input, ensure_ascii=False)
            entries.append([ts, "tool_use", str(payload.get("name") or item_type), text, TOOL_INPUT_LIMIT])
        elif item_type.endswith("_call_output"):
            output = payload.get("output")
            text = output if isinstance(output, str) else _flatten_blocks(output)
            entries.append([ts, "tool_result", None, text, TOOL_RESULT_LIMIT])

    context_seen = set()
    for ts, role, tool, text, limit in entries:
        if not text.strip():
            continue
        if role == "unconfirmed":
            # A rollout with no typed-prompt events at all is an older format:
            # there the shape of the text is all there is to go on.
            role = "context" if saw_typed_event or _looks_injected(text) else "user"
        if role == "context":
            if text in context_seen:  # the same block is injected every turn
                continue
            context_seen.add(text)
        parsed.messages.append(Message(len(parsed.messages), ts, role, tool, _clip(text, limit)))
    return parsed


_IMAGE_WRAPPER = re.compile(r"\s*</?image\b[^>]*>\s*$")


def _codex_prompt_text(content: Any) -> str:
    """A Codex user message as text, without the tags Codex wraps around an attached image,
    so the response_item copy and the event copy of one prompt compare equal."""
    if isinstance(content, list):
        content = [
            block
            for block in content
            if not (isinstance(block, dict) and isinstance(block.get("text"), str) and _IMAGE_WRAPPER.match(block["text"]))
        ]
    return _flatten_blocks(content).strip()


def _looks_injected(text: str) -> bool:
    stripped = text.lstrip()
    return bool(re.match(r"<[A-Za-z_][\w:-]*", stripped)) or stripped.startswith("# AGENTS.md instructions")


def _apply_codex_identity(parsed: ParsedSession, meta: Dict[str, Any]) -> None:
    """`id` names this thread; `session_id` names the root thread, which a
    subagent shares with its parent. Older rollouts have only `session_id`."""
    thread_id = meta.get("id") if isinstance(meta.get("id"), str) else None
    root_id = meta.get("session_id") if isinstance(meta.get("session_id"), str) else None
    if thread_id or root_id:
        parsed.session_id = str(thread_id or root_id)
    source = meta.get("source")
    subagent = source.get("subagent") if isinstance(source, dict) else None
    parent = meta.get("parent_thread_id") if isinstance(meta.get("parent_thread_id"), str) else None
    if parent is None and isinstance(subagent, dict) and isinstance(subagent.get("thread_spawn"), dict):
        spawned_from = subagent["thread_spawn"].get("parent_thread_id")
        parent = spawned_from if isinstance(spawned_from, str) else None
    if parent is None and root_id and root_id != parsed.session_id:
        parent = root_id
    if subagent is not None or parent is not None:
        parsed.is_subagent = True
        parsed.parent_session_id = parent


def _parse_job(job: Tuple[str, str, str]) -> ParsedSession:
    source, path, root = job
    parser = parse_claude_file if source == "claude" else parse_codex_file
    return parser(Path(path), Path(root))


def scanned_roots(claude_root: Optional[Path], codex_root: Optional[Path]) -> List[Tuple[str, str]]:
    """The transcript folders that exist right now, as (source, absolute path)."""
    roots = []
    for source, root in (("claude", claude_root), ("codex", codex_root)):
        if root is not None and root.is_dir():
            roots.append((source, os.path.abspath(str(root))))
    return roots


def discover(claude_root: Optional[Path], codex_root: Optional[Path]) -> List[Tuple[str, str, str]]:
    jobs: List[Tuple[str, str, str]] = []
    for source, root in scanned_roots(claude_root, codex_root):
        if source == "claude":
            jobs += [("claude", str(p), root) for p in Path(root).rglob("*.jsonl")]
            continue
        plain = {str(p) for p in Path(root).rglob("rollout-*.jsonl")}
        jobs += [("codex", path, root) for path in plain]
        # While Codex compresses a rollout both copies exist; index one of them.
        jobs += [
            ("codex", str(p), root)
            for p in Path(root).rglob("rollout-*.jsonl.zst")
            if _strip_suffix(str(p), ".zst") not in plain
        ]
    return jobs


def _owner_only(path: str) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _create_owner_only(path: str) -> None:
    """Create the file if it is missing, so it never exists with wider permissions."""
    os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
    _owner_only(path)


def connect(db_path: Path, read_only: bool = False) -> sqlite3.Connection:
    if read_only:
        # as_uri escapes "#", "?" and "%", which would otherwise cut the file name short.
        uri = Path(os.path.abspath(str(db_path))).as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
    else:
        # The index holds transcript text, which can include anything typed or
        # printed in a session: keep it readable by its owner only. A folder
        # that already exists is left as its owner set it.
        db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _create_owner_only(str(db_path))
        connection = sqlite3.connect(str(db_path), timeout=30)
        if _schema_version(connection) not in (None, SCHEMA_VERSION):
            connection.executescript(
                "DROP TABLE IF EXISTS messages_fts; DROP TABLE IF EXISTS messages; DROP TABLE IF EXISTS sessions;"
                " DROP TABLE IF EXISTS files; DROP TABLE IF EXISTS meta;"
            )
        connection.executescript(SCHEMA)
        connection.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
        connection.commit()
    connection.row_factory = sqlite3.Row
    return connection


def _schema_version(connection: sqlite3.Connection) -> Optional[str]:
    """None for a file with no index in it yet; "1" for the first layout, which did not record one."""
    if connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'meta'").fetchone() is None:
        return None
    row = connection.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    return str(row[0]) if row else "1"


def _root_key(source: str, root: str) -> str:
    return f"refreshed_at:{source}:{root}"


def _acquire(lock: IO[str], wait_seconds: float) -> bool:
    if fcntl is None:
        return True
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.2)


def _pool_context() -> Any:
    # Not fork: a forked worker inherits the open lock file, and if the
    # indexing process is killed the idle workers would hold the lock forever.
    methods = multiprocessing.get_all_start_methods()
    return multiprocessing.get_context("forkserver" if "forkserver" in methods else "spawn")


def _exit_with_parent(parent_pid: int) -> None:
    """Worker start-up: stop this worker once the indexing process is gone."""
    if os.name != "posix":
        return

    def watch() -> None:
        while True:
            time.sleep(1)
            try:
                os.kill(parent_pid, 0)
            except ProcessLookupError:
                os._exit(0)
            except OSError:  # it exists but belongs to someone else
                pass

    threading.Thread(target=watch, daemon=True).start()


def _delete_session_rows(connection: sqlite3.Connection, path: str) -> None:
    old = connection.execute("SELECT session_pk FROM sessions WHERE path = ?", (path,)).fetchone()
    if old is not None:
        connection.execute(
            "INSERT INTO messages_fts(messages_fts, rowid, tool, text) "
            "SELECT 'delete', id, tool, text FROM messages WHERE session_pk = ?",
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
            "INSERT INTO messages_fts(rowid, tool, text) SELECT id, tool, text FROM messages WHERE session_pk = ?",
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
    wait_for_lock: float = 0.0,
) -> Dict[str, int]:
    """Index every transcript that is new or changed, and drop the ones that are gone.

    Returns counts. `skipped_locked` is 1 when another process was refreshing
    this index for the whole of `wait_for_lock` seconds; nothing is changed
    in that case.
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
    _create_owner_only(str(db_path) + ".lock")
    with open(str(db_path) + ".lock", "r+") as lock:
        if not _acquire(lock, wait_for_lock):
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
        # Only under a folder that was listed just now: an index shared by two
        # configuration folders keeps both, and a folder that is missing for
        # the moment (unmounted, renamed) keeps what was indexed from it.
        roots = scanned_roots(claude_root, codex_root)
        listed = [os.path.join(root, "") for _, root in roots]
        with connection:
            for path in set(known) - seen_paths:
                if any(path.startswith(root) for root in listed):
                    _delete_session_rows(connection, path)
                    counts["files_removed"] += 1

        started = time.monotonic()

        def keep(parsed: ParsedSession) -> None:
            store(connection, parsed)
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

            settled = set()  # paths stored or given up on, so the fallback does not repeat them
            paths = {}  # type: Dict[Future[ParsedSession], str]

            def collect(done: Iterable["Future[ParsedSession]"]) -> None:
                for future in done:
                    try:
                        keep(future.result())
                    except BrokenProcessPool:
                        raise
                    except Exception as error:
                        failed(error)
                    settled.add(paths.pop(future))

            # A bounded window keeps parsed-but-unwritten sessions from piling up in memory.
            window = workers * 2
            try:
                with ProcessPoolExecutor(
                    max_workers=workers,
                    mp_context=_pool_context(),
                    initializer=_exit_with_parent,
                    initargs=(os.getpid(),),
                ) as pool:
                    pending = set()
                    for _, job in jobs:
                        future = pool.submit(_parse_job, job)
                        paths[future] = job[1]
                        pending.add(future)
                        if len(pending) >= window:
                            done, pending = wait(pending, return_when=FIRST_COMPLETED)
                            collect(done)
                    collect(pending)
            except (BrokenProcessPool, OSError) as error:
                # Worker processes could not start or died: low memory, or a
                # sandbox that forbids them (there the failure is a plain
                # PermissionError from the first submit). Finish in this
                # process, slower but complete.
                print(f"note: parallel indexing failed ({error!r}); continuing in one process", file=sys.stderr, flush=True)
                parse_inline(job for _, job in jobs if job[1] not in settled)
        if counts["files_indexed"] > 500:
            connection.execute("INSERT INTO messages_fts(messages_fts) VALUES ('optimize')")
        # One time for the index and one for each folder listed just now: a
        # folder this index has not seen, or has not seen lately, is stale
        # however recently another one was refreshed.
        finished = str(time.time())
        for key in ["refreshed_at"] + [_root_key(source, root) for source, root in roots]:
            connection.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, finished))
        connection.commit()
        connection.close()
    return counts


def seconds_since_refresh(db_path: Path, roots: Optional[List[Tuple[str, str]]] = None) -> Optional[float]:
    """Seconds since the least recently refreshed of `roots` (as scanned_roots
    gives them), or since any refresh when no roots are given. None when there
    is no usable index yet, or one of the roots has never been indexed."""
    if not db_path.exists():
        return None
    try:
        connection = connect(db_path, read_only=True)
    except sqlite3.Error:
        return None
    try:
        if _schema_version(connection) != SCHEMA_VERSION:
            return None
        times = dict(connection.execute("SELECT key, value FROM meta WHERE key LIKE 'refreshed_at%'").fetchall())
    except sqlite3.Error:
        return None
    finally:
        connection.close()
    keys = [_root_key(source, root) for source, root in roots] if roots else ["refreshed_at"]
    if any(key not in times for key in keys):
        return None
    return max(0.0, time.time() - min(float(times[key]) for key in keys))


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
        " snippet(messages_fts, 1, '>>', '<<', ' ... ', 40) AS snippet"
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


class AmbiguousSession(Exception):
    """The start of a session id that more than one session has."""

    def __init__(self, candidates: List[Dict[str, Any]]) -> None:
        super().__init__("more than one session id starts that way")
        self.candidates = candidates


def find_sessions(connection: sqlite3.Connection, session_id: str) -> List[Dict[str, Any]]:
    """The session with exactly this id; failing that, every session whose id starts with it."""
    columns = "session_pk, session_id, project, first_ts, path"
    exact = connection.execute(f"SELECT {columns} FROM sessions WHERE session_id = ?", (session_id,)).fetchall()
    if exact:
        return [dict(row) for row in exact]
    started = connection.execute(
        f"SELECT {columns} FROM sessions WHERE substr(session_id, 1, ?) = ? ORDER BY first_ts LIMIT 20",
        (len(session_id), session_id),
    ).fetchall()
    return [dict(row) for row in started]


def show(connection: sqlite3.Connection, session_id: str, seq: int, context: int) -> List[Dict[str, Any]]:
    """Messages around one hit. The session may be named by the start of its id,
    as long as only one session's id starts that way."""
    # One read transaction for both steps: a refresh that lands in between
    # can delete this session and hand its row number to another one.
    own_transaction = not connection.in_transaction
    if own_transaction:
        connection.execute("BEGIN")
    try:
        sessions = find_sessions(connection, session_id)
        if not sessions:
            return []
        if len({session["session_id"] for session in sessions}) > 1:
            raise AmbiguousSession(sessions)
        marks = ",".join("?" for _ in sessions)
        rows = connection.execute(
            "SELECT s.session_id, s.project, s.path, m.seq, m.ts, m.role, m.tool, m.text FROM messages m"
            " JOIN sessions s ON s.session_pk = m.session_pk"
            f" WHERE s.session_pk IN ({marks}) AND m.seq BETWEEN ? AND ?"
            " ORDER BY s.session_pk, m.seq",
            [session["session_pk"] for session in sessions] + [seq - context, seq + context],
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        if own_transaction:
            connection.execute("ROLLBACK")


# What a statement given to `sql` may do: read. The read-only connection
# alone does not stop VACUUM INTO or ATTACH from writing a copy elsewhere.
_SQL_READ_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),
}


def _read_only_authorizer(action: int, first: Optional[str], *_: Any) -> int:
    if action in _SQL_READ_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and first == "data_version":  # full-text search asks this itself
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def run_sql(connection: sqlite3.Connection, statement: str, limit: int) -> List[Dict[str, Any]]:
    """Run one SELECT. Raises ValueError for anything else, sqlite3.Error when it fails."""
    if not re.match(r"\s*(select|with)\b", statement, re.IGNORECASE):
        raise ValueError("sql takes one SELECT statement")
    connection.set_authorizer(_read_only_authorizer)
    try:
        return [dict(row) for row in connection.execute(statement).fetchmany(limit)]
    finally:
        connection.set_authorizer(None)


def _json_fallback(value: Any) -> str:
    return f"<{len(value)} bytes>" if isinstance(value, (bytes, bytearray)) else repr(value)


def _print_rows(rows: Iterable[Dict[str, Any]]) -> None:
    for row in rows:
        print(json.dumps(row, ensure_ascii=False, default=_json_fallback))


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


def _refresh_if_stale(arguments: argparse.Namespace, db_path: Path) -> bool:
    """Bring the index up to date when it is old. False when there is no finished index to search."""
    if arguments.no_refresh:
        return True
    age = seconds_since_refresh(db_path, scanned_roots(_claude_root(arguments), _codex_root(arguments)))
    if age is not None and age < arguments.max_age:
        return True
    if age is None:
        print("indexing these sessions for the first time; this can take a minute", file=sys.stderr, flush=True)
    try:
        # A first build by another session is waited for: searching a
        # half-built index would report "not found" for things that are there.
        counts = build(
            db_path,
            _claude_root(arguments),
            _codex_root(arguments),
            arguments.workers,
            wait_for_lock=FIRST_BUILD_WAIT_SECONDS if age is None else 0.0,
        )
    except Exception as error:  # a full disk or a damaged index must not hide what is already indexed
        if age is None:
            print(f"error: the index could not be built: {error!r}", file=sys.stderr)
            return False
        print(
            f"note: the index could not be refreshed ({error!r}); searching it as it was {round(age)} seconds ago",
            file=sys.stderr,
        )
        return True
    _report_problems(counts)
    if counts["skipped_locked"]:
        if age is None:
            print(
                "error: another session is still indexing these sessions for the first time; try again in a minute",
                file=sys.stderr,
            )
            return False
        print(
            f"note: another session is refreshing the index; searching it as it was {round(age)} seconds ago",
            file=sys.stderr,
        )
    return True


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
    search_parser.add_argument("--role", choices=["user", "assistant", "tool_use", "tool_result", "summary", "context"])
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
        if counts["skipped_locked"]:
            print("note: another refresh of this index is already running; nothing was done", file=sys.stderr)
        return 0

    if not _refresh_if_stale(arguments, db_path):
        return 1
    if not db_path.exists():
        print(f"no index at {db_path} and nothing to build it from", file=sys.stderr)
        return 1
    connection = None  # type: Optional[sqlite3.Connection]
    try:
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
            _print_rows(run_sql(connection, arguments.statement, arguments.limit))
        elif arguments.command == "stats":
            summary: Dict[str, Any] = {"index": str(db_path)}
            for table in ("files", "sessions", "messages"):
                summary[table] = connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            span = connection.execute("SELECT min(first_ts), max(last_ts) FROM sessions").fetchone()
            summary["first_message"], summary["last_message"] = span[0], span[1]
            age = seconds_since_refresh(db_path, scanned_roots(_claude_root(arguments), _codex_root(arguments)))
            summary["seconds_since_refresh"] = None if age is None else round(age)
            print(json.dumps(summary))
    except AmbiguousSession as error:
        print(f"error: more than one session id starts with {arguments.session_id!r}; give more of it:", file=sys.stderr)
        for candidate in error.candidates:
            print(f"  {candidate['session_id']}  {candidate['first_ts']}  {candidate['project']}", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except sqlite3.Error as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    finally:
        if connection is not None:
            connection.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
