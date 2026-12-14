"""Persistent scan index. Reconcile offline changes without rereading file contents."""

import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from stat import S_ISDIR, S_ISREG

from .DiskCare import unsafe
from .engine import DATA, safe


class Cancelled(Exception):
    pass


def database():
    path = DATA / "inventory.sqlite"
    for attempt in range(2):
        db = sqlite3.connect(path)
        try:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS files(
                    path TEXT PRIMARY KEY, parent TEXT, size INTEGER, modified INTEGER,
                    directory INTEGER, first_seen REAL);
                CREATE INDEX IF NOT EXISTS children ON files(parent);
                CREATE TABLE IF NOT EXISTS folders(path TEXT PRIMARY KEY, stamp INTEGER);
                CREATE TABLE IF NOT EXISTS snapshots(
                    id TEXT PRIMARY KEY, created REAL, scope TEXT, mode TEXT, metrics TEXT);
            """)
            return db
        except sqlite3.DatabaseError as exc:
            db.close()
            if attempt or getattr(exc, "sqlite_errorcode", None) not in (11, 26):
                raise
            for suffix in ("", "-wal", "-shm"):
                item = Path(str(path) + suffix)
                if item.exists():
                    item.rename(item.with_name(item.name + ".damaged-" + str(time.time_ns())))


class Entry:
    def __init__(self, path, info):
        self.path, self.name, self.info = path, os.path.basename(path), info

    def stat(self, **kw):
        return self.info

    def is_dir(self, **kw):
        return S_ISDIR(self.info.st_mode)

    def is_file(self, **kw):
        return S_ISREG(self.info.st_mode)


class Catalog:
    def __init__(self, db, full, cancel, metrics):
        self.db, self.full, self.cancel, self.metrics = db, full, cancel, metrics

    def remove(self, path):
        self.db.execute(
            """WITH RECURSIVE tree(path) AS (
            SELECT ? UNION ALL SELECT f.path FROM files f JOIN tree t ON f.parent=t.path)
            DELETE FROM folders WHERE path IN tree""",
            (path,),
        )
        self.db.execute(
            """WITH RECURSIVE tree(path) AS (
            SELECT ? UNION ALL SELECT f.path FROM files f JOIN tree t ON f.parent=t.path)
            DELETE FROM files WHERE path IN tree""",
            (path,),
        )
        self.metrics["removed"] += 1

    def entries(self, path):
        if self.cancel.is_set():
            raise Cancelled
        stamp = os.stat(path, follow_symlinks=False).st_mtime_ns
        if not safe(Path(path)):
            raise PermissionError(path)
        old = {
            r[0]: r[1:]
            for r in self.db.execute(
                "SELECT path,size,modified,directory FROM files WHERE parent=?", (path,)
            )
        }
        unchanged = (
            not self.full
            and self.db.execute("SELECT 1 FROM folders WHERE path=? AND stamp=?", (path, stamp)).fetchone()
        )
        if unchanged:
            self.metrics["reused_dirs"] += 1
            paths = tuple(old)
        else:
            self.metrics["enumerated_dirs"] += 1
            with os.scandir(path) as items:
                paths = []
                for item in items:
                    if self.cancel.is_set():
                        raise Cancelled
                    paths.append(item.path)
        clean = True
        for child in paths:
            if self.cancel.is_set():
                raise Cancelled
            self.metrics["checked"] += 1
            if self.metrics["checked"] % 1024 == 0:
                time.sleep(0.005)
            if child == str(DATA) or os.path.basename(child).lower() in (
                ".witchup-vault-hold",
                ".disksense-hold",
            ):
                continue
            try:
                info = os.stat(child, follow_symlinks=False)
            except OSError:
                clean = False
                self.metrics["unreadable"] += 1
                continue
            if unsafe(info):
                continue
            current = (info.st_size, info.st_mtime_ns, int(S_ISDIR(info.st_mode)))
            previous = old.pop(child, None)
            if previous != current:
                if previous and previous[2] != current[2]:
                    self.remove(child)
                self.db.execute(
                    """INSERT INTO files VALUES(?,?,?,?,?,?)
                    ON CONFLICT(path) DO UPDATE SET size=excluded.size,modified=excluded.modified,
                    directory=excluded.directory""",
                    (child, path, *current, time.time()),
                )
                self.metrics["changed"] += 1
            yield Entry(child, info)
        for missing in old:
            if self.cancel.is_set():
                raise Cancelled
            self.remove(missing)
        if not clean or stamp != os.stat(path).st_mtime_ns:
            self.db.execute("DELETE FROM folders WHERE path=?", (path,))
        elif not unchanged:
            self.db.execute("INSERT OR REPLACE INTO folders VALUES(?,?)", (path, stamp))

    @contextmanager
    def listing(self, path):
        yield self.entries(path)
