"""The chat store (plan 5.4): SQLite in WAL mode at <data dir>/assistant.db, the folder at mode 700. Numbered
migrations run on start. Messages, tool calls and model calls are append-only (triggers refuse UPDATE and DELETE).
Times are stored with their UTC offset. One connection per operation; the service runs as one worker."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

MIGRATIONS = [
    # 1: chats, turns, the tool and model calls of each turn, question counts and recorded model answers.
    """
    CREATE TABLE chats (
        chat_id TEXT PRIMARY KEY, case_id TEXT NOT NULL, user_id TEXT NOT NULL, product TEXT,
        started_at TEXT NOT NULL, last_at TEXT NOT NULL, busy_until TEXT);
    CREATE INDEX chats_by_user_case ON chats (user_id, case_id, last_at);
    CREATE TABLE messages (
        message_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL REFERENCES chats(chat_id), seq INTEGER NOT NULL,
        question TEXT NOT NULL, reply_json TEXT NOT NULL, confidence TEXT, error TEXT, created_at TEXT NOT NULL,
        ms INTEGER NOT NULL, UNIQUE (chat_id, seq));
    CREATE TABLE tool_calls (
        id TEXT PRIMARY KEY, message_id TEXT NOT NULL, round INTEGER NOT NULL, r_id TEXT, tool TEXT NOT NULL,
        input_json TEXT NOT NULL, status TEXT NOT NULL, result_json TEXT NOT NULL, ms INTEGER NOT NULL);
    CREATE TABLE model_calls (
        id TEXT PRIMARY KEY, message_id TEXT, at TEXT NOT NULL, task TEXT NOT NULL, case_ref TEXT, provider TEXT,
        model TEXT, mode TEXT, source TEXT, request_key TEXT, attempt INTEGER, status TEXT NOT NULL,
        error_code TEXT, kind TEXT, http_status INTEGER, latency_ms INTEGER, input_tokens INTEGER,
        cached_tokens INTEGER, output_tokens INTEGER, total_tokens INTEGER, retry_after_s REAL);
    CREATE INDEX model_calls_by_at ON model_calls (at);
    CREATE TABLE question_counts (
        user_id TEXT NOT NULL, bucket TEXT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY (user_id, bucket));
    CREATE TABLE recordings (
        request_hash TEXT PRIMARY KEY, response_json TEXT NOT NULL, recorded_at TEXT NOT NULL, model TEXT);
    CREATE TRIGGER messages_no_update BEFORE UPDATE ON messages BEGIN SELECT RAISE(ABORT, 'messages are append-only'); END;
    CREATE TRIGGER messages_no_delete BEFORE DELETE ON messages BEGIN SELECT RAISE(ABORT, 'messages are append-only'); END;
    CREATE TRIGGER tool_calls_no_update BEFORE UPDATE ON tool_calls BEGIN SELECT RAISE(ABORT, 'tool_calls are append-only'); END;
    CREATE TRIGGER tool_calls_no_delete BEFORE DELETE ON tool_calls BEGIN SELECT RAISE(ABORT, 'tool_calls are append-only'); END;
    CREATE TRIGGER model_calls_no_update BEFORE UPDATE ON model_calls BEGIN SELECT RAISE(ABORT, 'model_calls are append-only'); END;
    CREATE TRIGGER model_calls_no_delete BEFORE DELETE ON model_calls BEGIN SELECT RAISE(ABORT, 'model_calls are append-only'); END;
    """,
    # 2: the trace of each question (trace.py): its steps in order, its totals and the limit that stopped it.
    """
    CREATE TABLE traces (
        message_id TEXT PRIMARY KEY, trace_json TEXT NOT NULL, created_at TEXT NOT NULL);
    CREATE TRIGGER traces_no_update BEFORE UPDATE ON traces BEGIN SELECT RAISE(ABORT, 'traces are append-only'); END;
    CREATE TRIGGER traces_no_delete BEFORE DELETE ON traces BEGIN SELECT RAISE(ABORT, 'traces are append-only'); END;
    """,
]

MODEL_CALL_COLUMNS = ("id", "message_id", "at", "task", "case_ref", "provider", "model", "mode", "source",
                      "request_key", "attempt", "status", "error_code", "kind", "http_status", "latency_ms",
                      "input_tokens", "cached_tokens", "output_tokens", "total_tokens", "retry_after_s")
TOOL_CALL_COLUMNS = ("id", "message_id", "round", "r_id", "tool", "input_json", "status", "result_json", "ms")


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="milliseconds")


class Store:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        os.chmod(self.folder, 0o700)
        self.path = self.folder / "assistant.db"
        self.migrated = self._migrate()

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            yield c
        finally:
            c.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise

    def _migrate(self) -> int:
        """Runs the migrations not yet applied; returns how many ran."""
        with self.tx() as c:
            version = c.execute("PRAGMA user_version").fetchone()[0]
            for n, sql in enumerate(MIGRATIONS[version:], start=version + 1):
                for statement in _statements(sql):
                    c.execute(statement)
                c.execute(f"PRAGMA user_version = {n}")
            return len(MIGRATIONS) - version

    # --- chats ---------------------------------------------------------------------------------------------------

    def chat(self, chat_id: str) -> dict | None:
        with self.conn() as c:
            row = c.execute("SELECT * FROM chats WHERE chat_id = ?", (chat_id,)).fetchone()
        return dict(row) if row else None

    def create_chat(self, chat_id: str, case_id: str, user_id: str, product: str | None) -> None:
        t = iso(now())
        with self.tx() as c:
            c.execute("INSERT INTO chats (chat_id, case_id, user_id, product, started_at, last_at) VALUES (?,?,?,?,?,?)",
                      (chat_id, case_id, user_id, product, t, t))

    def lock(self, chat_id: str, hold_s: float) -> bool:
        """Takes the chat's lock until now + hold_s; False when another question still holds it."""
        t = now()
        with self.tx() as c:
            cur = c.execute("UPDATE chats SET busy_until = ? WHERE chat_id = ? AND (busy_until IS NULL OR busy_until < ?)",
                            (iso(t + timedelta(seconds=hold_s)), chat_id, iso(t)))
            return cur.rowcount == 1

    def unlock(self, chat_id: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE chats SET busy_until = NULL WHERE chat_id = ?", (chat_id,))

    def history(self, chat_id: str, turns: int) -> list[dict]:
        """The last `turns` answered turns of the chat, oldest first: question, answer text and its confidence."""
        if turns <= 0:
            return []
        with self.conn() as c:
            rows = c.execute("SELECT question, reply_json, confidence FROM messages WHERE chat_id = ? AND error IS NULL "
                             "ORDER BY seq DESC LIMIT ?", (chat_id, turns)).fetchall()
        out = []
        for r in reversed(rows):
            answer = json.loads(r["reply_json"]).get("answer") or ""
            out.append({"question": r["question"], "answer": answer, "confidence": r["confidence"]})
        return out

    def save_turn(self, *, chat_id: str, message_id: str, question: str, reply: dict, confidence: str | None,
                  error: str | None, ms: int, tool_calls: list[dict], model_calls: list[dict],
                  trace: dict | None = None) -> None:
        """The turn, its tool calls, its model calls and its trace in one transaction; the chat's last time moves on."""
        t = iso(now())
        with self.tx() as c:
            seq = c.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM messages WHERE chat_id = ?", (chat_id,)).fetchone()[0]
            c.execute("INSERT INTO messages (message_id, chat_id, seq, question, reply_json, confidence, error, created_at, ms) "
                      "VALUES (?,?,?,?,?,?,?,?,?)",
                      (message_id, chat_id, seq, question, json.dumps(reply, ensure_ascii=False), confidence, error, t, ms))
            for row in tool_calls:
                c.execute(f"INSERT INTO tool_calls ({','.join(TOOL_CALL_COLUMNS)}) VALUES ({','.join('?' * len(TOOL_CALL_COLUMNS))})",
                          tuple(row.get(k) for k in TOOL_CALL_COLUMNS))
            for row in model_calls:
                self._insert_model_call(c, {**row, "message_id": message_id})
            if trace is not None:
                c.execute("INSERT INTO traces (message_id, trace_json, created_at) VALUES (?,?,?)",
                          (message_id, json.dumps(trace, ensure_ascii=False, default=str), t))
            c.execute("UPDATE chats SET last_at = ? WHERE chat_id = ?", (t, chat_id))

    def trace(self, message_id: str) -> dict | None:
        """A question's trace with its turn (chat, case, user, question, answer, confidence) and its tool calls'
        results, or None when the message is unknown. A turn saved before traces were kept has `trace: None`."""
        with self.conn() as c:
            m = c.execute("SELECT m.message_id, m.chat_id, m.seq, m.question, m.reply_json, m.confidence, m.error, "
                          "m.created_at, m.ms, ch.case_id, ch.user_id FROM messages m JOIN chats ch "
                          "ON ch.chat_id = m.chat_id WHERE m.message_id = ?", (message_id,)).fetchone()
            if m is None:
                return None
            t = c.execute("SELECT trace_json FROM traces WHERE message_id = ?", (message_id,)).fetchone()
            calls = c.execute("SELECT round, r_id, tool, input_json, status, result_json, ms FROM tool_calls "
                              "WHERE message_id = ? ORDER BY round, rowid", (message_id,)).fetchall()
        try:
            reply = json.loads(m["reply_json"] or "{}")
        except ValueError:
            reply = {}
        reply = reply if isinstance(reply, dict) else {}
        return {"message_id": m["message_id"], "chat_id": m["chat_id"], "seq": m["seq"], "case_id": m["case_id"],
                "user_id": m["user_id"], "asked_at": m["created_at"], "ms": m["ms"], "question": m["question"],
                "answer": reply.get("answer"), "confidence": m["confidence"], "error": m["error"],
                "notes": reply.get("notes"), "trace": json.loads(t["trace_json"]) if t else None,
                "tool_results": [{**dict(r), "result": json.loads(r["result_json"])} for r in calls]}

    def recent_messages(self, limit: int, case_id: str | None = None) -> list[dict]:
        """The latest questions, newest first, with their trace totals (for `assistant.cli trace --last`)."""
        sql = ("SELECT m.message_id, m.created_at, m.question, m.confidence, m.error, ch.case_id, t.trace_json "
               "FROM messages m JOIN chats ch ON ch.chat_id = m.chat_id LEFT JOIN traces t ON t.message_id = m.message_id")
        args: list[Any] = []
        if case_id:
            sql += " WHERE ch.case_id = ?"
            args.append(case_id)
        sql += " ORDER BY m.created_at DESC, m.rowid DESC LIMIT ?"
        args.append(limit)
        with self.conn() as c:
            rows = c.execute(sql, args).fetchall()
        out = []
        for r in rows:
            t = json.loads(r["trace_json"]) if r["trace_json"] else None
            out.append({"message_id": r["message_id"], "asked_at": r["created_at"], "case_id": r["case_id"],
                        "question": r["question"], "confidence": r["confidence"], "error": r["error"],
                        "totals": t.get("totals") if t else None, "stopped_by": t.get("stopped_by") if t else None})
        return out

    @staticmethod
    def _insert_model_call(c: sqlite3.Connection, row: dict) -> None:
        c.execute(f"INSERT INTO model_calls ({','.join(MODEL_CALL_COLUMNS)}) VALUES ({','.join('?' * len(MODEL_CALL_COLUMNS))})",
                  tuple(row.get(k) for k in MODEL_CALL_COLUMNS))

    def chats(self, user_id: str, case_id: str, limit: int, before: str | None) -> list[dict]:
        sql = ("SELECT c.chat_id, c.started_at, c.last_at, "
               "(SELECT COUNT(*) FROM messages m WHERE m.chat_id = c.chat_id AND m.error IS NULL) AS turns, "
               "(SELECT question FROM messages m WHERE m.chat_id = c.chat_id ORDER BY seq LIMIT 1) AS first_question "
               "FROM chats c WHERE c.user_id = ? AND c.case_id = ?")
        args: list[Any] = [user_id, case_id]
        if before:
            sql += " AND c.last_at < ?"
            args.append(before)
        sql += " ORDER BY c.last_at DESC, c.chat_id DESC LIMIT ?"
        args.append(limit)
        with self.conn() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def messages(self, chat_id: str) -> list[dict]:
        with self.conn() as c:
            rows = c.execute("SELECT message_id, seq, question, reply_json, confidence, error, created_at FROM messages "
                             "WHERE chat_id = ? ORDER BY seq", (chat_id,)).fetchall()
        return [dict(r) for r in rows]

    # --- question counts -------------------------------------------------------------------------------------------

    def count_question(self, user_id: str, per_minute: int, per_day: int) -> bool:
        """Counts one question for the user; False (and nothing counted) when either limit is already reached."""
        t = now()
        minute, day = "m:" + t.strftime("%Y-%m-%dT%H:%M"), "d:" + t.strftime("%Y-%m-%d")
        with self.tx() as c:
            got = {r["bucket"]: r["count"] for r in c.execute(
                "SELECT bucket, count FROM question_counts WHERE user_id = ? AND bucket IN (?, ?)", (user_id, minute, day))}
            if got.get(minute, 0) >= per_minute or got.get(day, 0) >= per_day:
                return False
            for bucket in (minute, day):
                c.execute("INSERT INTO question_counts (user_id, bucket, count) VALUES (?, ?, 1) "
                          "ON CONFLICT (user_id, bucket) DO UPDATE SET count = count + 1", (user_id, bucket))
            # Old minute buckets are not needed once their minute is over.
            c.execute("DELETE FROM question_counts WHERE user_id = ? AND bucket LIKE 'm:%' AND bucket < ?",
                      (user_id, "m:" + (t - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M")))
            return True

    # --- recordings and the model call log ------------------------------------------------------------------------

    def recording(self, request_hash: str) -> dict | None:
        with self.conn() as c:
            row = c.execute("SELECT response_json FROM recordings WHERE request_hash = ?", (request_hash,)).fetchone()
        return json.loads(row["response_json"]) if row else None

    def record(self, request_hash: str, response: dict, model: str) -> None:
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO recordings (request_hash, response_json, recorded_at, model) VALUES (?,?,?,?)",
                      (request_hash, json.dumps(response, sort_keys=True), iso(now()), model))

    def all_recordings(self) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM recordings ORDER BY request_hash").fetchall()]

    def import_recordings(self, rows: list[dict]) -> int:
        n = 0
        with self.tx() as c:
            for r in rows:
                cur = c.execute("INSERT OR IGNORE INTO recordings (request_hash, response_json, recorded_at, model) "
                                "VALUES (?,?,?,?)", (r["request_hash"], r["response_json"], r["recorded_at"], r.get("model")))
                n += cur.rowcount
        return n

    def model_calls_between(self, lo: str, hi: str) -> list[dict]:
        with self.conn() as c:
            rows = c.execute(f"SELECT {','.join(MODEL_CALL_COLUMNS)} FROM model_calls WHERE at >= ? AND at < ? "
                             "ORDER BY at, rowid", (lo, hi)).fetchall()
        return [dict(r) for r in rows]


def _statements(sql: str) -> list[str]:
    """The statements of a migration, split so a trigger body's inner semicolons stay with it."""
    out, buf = [], []
    for line in sql.strip().splitlines():
        buf.append(line)
        joined = "\n".join(buf).strip()
        if joined.endswith(";") and (not joined.upper().startswith("CREATE TRIGGER") or joined.upper().endswith("END;")):
            out.append(joined)
            buf = []
    if "\n".join(buf).strip():
        out.append("\n".join(buf).strip())
    return out
