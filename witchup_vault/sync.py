"""Append-only local events and strictly acknowledged device-specific outbox."""

import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


class Audit:
    def __init__(self, path=None):
        self.path = path or Path(os.environ["LOCALAPPDATA"]) / "Witchup Vault" / "activity.sqlite"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS events(
              event TEXT PRIMARY KEY, device TEXT NOT NULL, project TEXT NOT NULL,
              task TEXT NOT NULL, execution TEXT NOT NULL, actor TEXT NOT NULL,
              action TEXT NOT NULL, state TEXT NOT NULL, at INTEGER NOT NULL,
              pid INTEGER, sent INTEGER NOT NULL DEFAULT 0);
            CREATE UNIQUE INDEX IF NOT EXISTS received ON events(device,execution) WHERE state='requested';
            CREATE INDEX IF NOT EXISTS pending ON events(device,sent);
            """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=2)
        try:
            with db:
                yield db
        finally:
            db.close()

    def reserve(self, r):
        try:
            self.record(r, "requested", r.actor)
        except sqlite3.IntegrityError:
            return False
        return True

    def record(self, r, state, actor, pid=None):
        with self.db() as db:
            db.execute(
                "INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,0)",
                (
                    str(uuid.uuid4()),
                    r.device,
                    r.project,
                    r.task,
                    r.id,
                    actor,
                    r.action,
                    state,
                    int(time.time()),
                    pid,
                ),
            )

    def history(self):
        with self.db() as db:
            rows = db.execute("""SELECT datetime(at,'unixepoch','localtime'),actor,project,task,execution,action,state,
            coalesce(pid,'-'),case sent when 1 then '已同步' else '待同步' end FROM events ORDER BY rowid DESC LIMIT 500""")
            return "\n".join(" · ".join(map(str, row)) for row in rows) or "暂无活动"

    def exchange(self, d, p):
        with self.db() as db:
            db.row_factory = sqlite3.Row
            batch = [
                dict(row)
                for row in db.execute(
                    "SELECT event,execution,task,project,state,at FROM events WHERE device=? AND project=? AND sent=0 ORDER BY rowid LIMIT 50",
                    (d.id, p.project.key if p else None),
                )
            ]
        result = d.post(
            "sync",
            {
                "device": d.id,
                "project": p.project.key if p else None,
                "agents": ["codex"] if p and p.enabled else [],
                "events": batch,
            },
        )
        if result.get("device") != d.id or result.get("ack") != [e["event"] for e in batch]:
            raise ConnectionError("回执不一致")
        with self.db() as db:
            db.executemany("UPDATE events SET sent=1 WHERE event=?", [(e["event"],) for e in batch])
        return result
