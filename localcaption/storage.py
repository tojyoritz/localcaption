"""Local SQLite log; current captions and every changed text/translation revision."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
import uuid

from .config import data_dir


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def srt_time(milliseconds: int) -> str:
    seconds, ms = divmod(max(0, int(milliseconds)), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def csv_safe(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


class LogStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else data_dir() / "LocalCaption.logs.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(self.path), timeout=10, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY, started_at TEXT NOT NULL, ended_at TEXT, mode TEXT NOT NULL DEFAULT 'microphone');
          CREATE TABLE IF NOT EXISTS captions (
            id TEXT PRIMARY KEY, session_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
            source TEXT NOT NULL, translation TEXT NOT NULL, state TEXT NOT NULL,
            start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL,
            revision INTEGER NOT NULL, active INTEGER NOT NULL, updated_at TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS captions_session ON captions(session_id, ordinal);
          CREATE TABLE IF NOT EXISTS revisions (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT, row_id TEXT NOT NULL,
            session_id TEXT NOT NULL, source TEXT NOT NULL, translation TEXT NOT NULL,
            state TEXT NOT NULL, revision INTEGER NOT NULL, active INTEGER NOT NULL,
            created_at TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS revisions_row ON revisions(row_id, event_id);
          CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
            level TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL);
        """)
        self.db.commit()

    def new_session(self, mode: str = "microphone") -> str:
        session_id = uuid.uuid4().hex
        with self.lock, self.db:
            self.db.execute("INSERT INTO sessions VALUES (?,?,NULL,?)", (session_id, utc_now(), mode))
        return session_id

    def end_session(self, session_id: str) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE sessions SET ended_at=? WHERE id=?", (utc_now(), session_id))

    def event(self, session_id: str, message: str, level: str = "info") -> None:
        with self.lock, self.db:
            self.db.execute("INSERT INTO events(session_id,level,message,created_at) VALUES (?,?,?,?)", (session_id,level,message,utc_now()))

    def save_rows(self, rows: list[dict]) -> None:
        with self.lock, self.db:
            for row in rows:
                old = self.db.execute("SELECT source,translation,state,revision,active FROM captions WHERE id=?", (row["id"],)).fetchone()
                signature = tuple(row[k] for k in ("source", "translation", "state", "revision", "active"))
                now = utc_now()
                values = tuple(row[k] for k in ("id","session_id","ordinal","source","translation","state","start_ms","end_ms","revision","active"))
                self.db.execute("""INSERT INTO captions VALUES (?,?,?,?,?,?,?,?,?,?,?)
                  ON CONFLICT(id) DO UPDATE SET source=excluded.source,translation=excluded.translation,
                  state=excluded.state,start_ms=excluded.start_ms,end_ms=excluded.end_ms,
                  revision=excluded.revision,active=excluded.active,updated_at=excluded.updated_at""", values + (now,))
                if old is None or tuple(old) != signature:
                    self.db.execute("INSERT INTO revisions(row_id,session_id,source,translation,state,revision,active,created_at) VALUES (?,?,?,?,?,?,?,?)",
                                    (row["id"],row["session_id"],*signature,now))

    def sessions(self) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute("SELECT * FROM sessions ORDER BY started_at DESC")]

    def rows(self, session_id: str, search: str = "") -> list[dict]:
        with self.lock:
            rows = [dict(r) for r in self.db.execute("SELECT * FROM captions WHERE session_id=? AND active=1 ORDER BY ordinal", (session_id,))]
        term = search.casefold()
        return [r for r in rows if not term or term in (r["source"] + "\n" + r["translation"]).casefold()]

    def revisions(self, row_id: str) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute("SELECT * FROM revisions WHERE row_id=? ORDER BY event_id", (row_id,))]

    def export(self, session_id: str, path: str | Path, format: str) -> None:
        path = Path(path)
        rows = self.rows(session_id)
        fmt = format.lower().lstrip(".")
        if fmt == "csv":
            with path.open("w", encoding="utf-8-sig", newline="") as out:
                fields = ("ordinal", "start_ms", "end_ms", "source", "translation", "state", "revision")
                writer = csv.writer(out)
                writer.writerow(fields)
                for r in rows:
                    writer.writerow([csv_safe(r[k]) for k in fields])
        elif fmt == "json":
            with self.lock:
                session = self.db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
                revisions = [dict(r) for r in self.db.execute("SELECT * FROM revisions WHERE session_id=? ORDER BY event_id", (session_id,))]
                events = [dict(r) for r in self.db.execute("SELECT * FROM events WHERE session_id=? ORDER BY id", (session_id,))]
            path.write_text(json.dumps(dict(session=dict(session) if session else None, captions=rows, revisions=revisions, events=events), ensure_ascii=False, indent=2), encoding="utf-8")
        elif fmt == "srt":
            # Use reviewed/final rows only. Timing is proportional within each utterance.
            chunks = []
            for r in rows:
                if r["translation"] and r["state"] in ("reviewed", "final"):
                    chunks.append(f"{len(chunks)+1}\n{srt_time(r['start_ms'])} --> {srt_time(max(r['start_ms']+1,r['end_ms']))}\n{r['translation']}\n")
            path.write_text("\n".join(chunks), encoding="utf-8")
        else:
            raise ValueError("CSV / JSON / SRT から選んでください。")

    def close(self) -> None:
        with self.lock:
            self.db.close()
