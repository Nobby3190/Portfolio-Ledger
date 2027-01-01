"""SQLite connection, migrations and backups."""

from __future__ import annotations

import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

# LEDGER_DATA_DIR points the app at another folder (demo data, testing) instead of the real one.
APP_DIR = Path(os.environ.get("LEDGER_DATA_DIR") or Path.home() / "Library" / "Application Support" / "帳本 Ledger")
MIGRATIONS = Path(__file__).parent / "migrations"
KEEP_BACKUPS = 10


class Db:
    """One connection shared by the UI and poller threads, serialized by a lock."""

    def __init__(self, path: Path | str) -> None:
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
        self.lock = threading.RLock()
        self.version = 0  # bumped around every write: caches of what the database holds key on it
        self.txs: tuple[int, list[Any]] | None = None  # repo.list_txs, at that version
        self._depth = 0  # nested write() blocks
        self._migrate()

    def _migrate(self) -> None:
        current = self.conn.execute("PRAGMA user_version").fetchone()[0]
        for f in sorted(MIGRATIONS.glob("*.sql")):
            version = int(f.name.split("_", 1)[0])
            if version <= current:
                continue
            with self.lock:
                self.conn.executescript(f"BEGIN;\n{f.read_text()}\nPRAGMA user_version = {version};\nCOMMIT;")

    @contextmanager
    def write(self, now: bool = False) -> Iterator[sqlite3.Connection]:
        """A transaction: commits on success, rolls back on any exception. Blocks nest: only the outermost
        one commits or rolls back, so several repo writes can be saved together.
        now: take SQLite's write lock here, not at the first change, so that nothing read inside can be changed by
        another copy of the app before it is written. Waits for that one up to 5 seconds, then sqlite3.OperationalError."""
        with self.lock:
            self.version += 1  # also before: a read inside the transaction already sees its changes
            self._depth += 1
            try:
                if now and not self.conn.in_transaction:
                    self.conn.execute("BEGIN IMMEDIATE")
                yield self.conn
                if self._depth == 1:
                    self.conn.commit()
            except BaseException:
                if self._depth == 1:
                    self.conn.rollback()
                raise
            finally:
                self._depth -= 1
                self.version += 1

    def query(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    def backup_to(self, dest: Path) -> None:
        with self.lock:
            _copy(self.conn, dest)


def _copy(conn: sqlite3.Connection, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(dest)) as out:  # `with connect()` alone only commits, never closes
        conn.backup(out)


def open_app_db() -> Db:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    path = APP_DIR / "data.db"
    if path.exists():
        auto_backup(path, APP_DIR / "backups")  # before Db() migrates, so a bad migration can be undone
    return Db(path)


def backup_app_db() -> Path:
    """The daily backup while the app stays open (poller)."""
    return auto_backup(APP_DIR / "data.db", APP_DIR / "backups")


def auto_backup(src: Path, folder: Path) -> Path:
    """Copy the database file aside on every launch and every new day, keeping the newest KEEP_BACKUPS copies."""
    dest = folder / f"data-{datetime.now():%Y%m%d-%H%M%S}.db"
    with closing(sqlite3.connect(src)) as conn:
        _copy(conn, dest)
    for old in sorted(folder.glob("data-*.db"))[:-KEEP_BACKUPS]:
        old.unlink(missing_ok=True)
    return dest
