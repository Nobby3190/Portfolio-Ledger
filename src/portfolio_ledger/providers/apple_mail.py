"""Card mail in Apple Mail: whether 國泰世華's can be read (check: counts only), and the card notices of every bank in
card_banks.py (find, read). No network; nothing under ~/Library/Mail is written.

Subjects are matched inside SQLite and never fetched, and senders are only compared, so none can end up in a result or the log."""

from __future__ import annotations

import fcntl
import logging
import os
import re
import sqlite3
import stat
import threading
import time
from collections.abc import Collection, Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from typing import Any, BinaryIO, NamedTuple

from ..services.card_banks import CATHAY, Bank

log = logging.getLogger(__name__)

MAIL = Path.home() / "Library" / "Mail"
DAYS = 120
BUSY_SECONDS = 2
TURN_SECONDS = 10  # how long to wait for another read in this process
MAX_MESSAGE = 30_000_000  # bytes
SHARED_FIRST, SHARED_SIZE = 0x40000002, 510  # the bytes SQLite locks in a database file (os.h)
KINDS = ("notice", "bill")  # Bank.notice, Bank.bill

_one_at_a_time = threading.Lock()

NEEDED = {
    "messages": {"sender", "subject", "date_received", "deleted"},
    "addresses": {"address"},
    "subjects": {"subject"},
}
QUERY = """
SELECT m.ROWID, m.date_received, a.address
FROM messages m
JOIN addresses a ON a.ROWID = m.sender
JOIN subjects s ON s.ROWID = m.subject
WHERE m.deleted = 0 AND m.date_received >= ? AND a.address LIKE '%' || ?
"""  # and the words of the subject


class Unreadable(Exception):
    """The index is there, but can't be read safely or isn't in the expected format."""


class MailError(Exception):
    """status: denied (no Full Disk Access), not_found (no Mail data) or failed."""

    def __init__(self, status: str) -> None:
        super().__init__(status)
        self.status = status


class Row(NamedTuple):
    id: int
    bank: str
    kind: str
    day: str  # received
    ref: str  # this copy of the mail: its number, and when it came in case Mail numbers everything anew


class Found(NamedTuple):
    ref: str
    bank: str
    day: str
    path: Path | None  # None: no file
    full: bool  # False: Mail has not downloaded all of it


@contextmanager
def _reading() -> Iterator[None]:
    """Whatever goes wrong becomes a MailError; the log gets a name or code, never a path or what is stored."""
    try:
        yield
    except PermissionError:
        raise MailError("denied") from None
    except sqlite3.Error as e:  # the name only: the message may quote what is stored
        log.warning("apple mail: %s", getattr(e, "sqlite_errorname", type(e).__name__))
        raise MailError("failed") from None
    except (Unreadable, OSError) as e:  # an OSError's text has the path
        log.warning("apple mail: %s", e if isinstance(e, Unreadable) else type(e).__name__)
        raise MailError("failed") from None


def mail_folder() -> Path:
    """~/Library/Mail, unless the data folder in LEDGER_DATA_DIR has a Mail folder of its own (demo data)."""
    own = os.environ.get("LEDGER_DATA_DIR")
    return Path(own) / "Mail" if own and (Path(own) / "Mail").is_dir() else MAIL


def check(root: Path | None = None, now: float | None = None) -> dict[str, Any]:
    """status: ok (with groups), or a MailError's."""
    try:
        with _reading():
            index = _index(root)
            rows = _read(index, {CATHAY: (time.time() if now is None else now) - DAYS * 86400})
            bodies = _bodies(index.parent.parent, {r.id for r in rows})
    except MailError as e:
        return {"status": e.status}
    return {"status": "ok", "days": DAYS, "groups": [_group(kind, rows, bodies) for kind in KINDS]}


def find(root: Path | None, since: Mapping[Bank, float], known: Collection[str]) -> tuple[set[str], list[Found]]:
    """Each bank's card notices received from its moment on: the refs of all, and where those not in `known` are,
    oldest first. Raises MailError."""
    with _reading():
        index = _index(root)
        rows = sorted((r for r in _read(index, since) if r.kind == "notice"), key=lambda r: (r.day, r.id))
        new = [r for r in rows if r.ref not in known]
        bodies = _bodies(index.parent.parent, {r.id for r in new})  # nothing new: doesn't look
    return {r.ref for r in rows}, [Found(r.ref, r.bank, r.day, b and b[1], bool(b and b[0])) for r in new for b in [bodies.get(r.id)]]


def read(path: Path) -> bytes | None:
    """The message in an .emlx file (its length on a line, the message, a plist). None: gone, or not all there yet;
    b"" when it isn't such a file. Raises MailError."""
    with _reading():
        try:
            with _open(path) as f:
                data = f.read(MAX_MESSAGE)
        except FileNotFoundError:
            return None
        except Unreadable:
            return b""
    head, newline, rest = data.partition(b"\n")
    if not newline and len(head) < 20:
        return None
    if not re.fullmatch(rb"[0-9]{1,9}\s*", head) or len(data) == MAX_MESSAGE:
        return b""
    return rest[: int(head)] if len(rest) >= int(head) else None


def _open(path: Path) -> BinaryIO:
    """Regular files only: opening a named pipe would wait forever."""
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise Unreadable("not a regular file")
    f = os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb")
    if stat.S_ISREG(os.fstat(f.fileno()).st_mode):
        return f
    f.close()
    raise Unreadable("not a regular file")


def _index(root: Path | None) -> Path:
    index = _find_index(root or mail_folder())
    if index is None:
        raise MailError("not_found")
    return index


@contextmanager
def _turn() -> Iterator[None]:
    if not _one_at_a_time.acquire(timeout=TURN_SECONDS):
        raise Unreadable("another read is taking long")
    try:
        yield
    finally:
        _one_at_a_time.release()


def _find_index(root: Path) -> Path | None:
    """The Envelope Index of the highest V<number> folder that has one."""
    try:
        names = os.listdir(root)
    except (FileNotFoundError, NotADirectoryError):
        return None
    versions = sorted((int(n[1:]) for n in names if re.fullmatch(r"V[0-9]+", n)), reverse=True)
    for v in versions:
        path = root / f"V{v}" / "MailData" / "Envelope Index"
        try:
            path.stat()  # not exists(), which hides a PermissionError
        except (FileNotFoundError, NotADirectoryError):
            continue
        return path
    return None


def _read(index: Path, since: Mapping[Bank, float]) -> list[Row]:
    # Closing any handle on a file drops all of this process's locks on it, so one check at a time, and f outlives c.
    with _turn(), _open(index) as f:  # PermissionError here: no Full Disk Access
        # SQLite's own SHARED lock, taken before looking for -wal and -shm: Mail deletes them when it quits, and
        # SQLite would then create a new -wal even with mode=ro. Without the exclusive lock Mail leaves them for
        # next time, as it does for any other reader; it can still write meanwhile.
        try:
            fcntl.lockf(f, fcntl.LOCK_SH | fcntl.LOCK_NB, SHARED_SIZE, SHARED_FIRST)
        except OSError as e:  # may be a PermissionError too
            raise Unreadable("database locked") from e
        # Mail uses WAL. In any other mode SQLite drops the lock after the first statement, so leave that alone.
        if f.read(20)[18:] != b"\x02\x02":
            raise Unreadable("not in WAL mode")
        if not all(index.with_name(index.name + end).is_file() for end in ("-wal", "-shm")):
            raise Unreadable("WAL files missing")
        # readonly_shm: mode=ro alone still updates the -shm. (immutable=1 misses mail that is only in the -wal so far.)
        with closing(sqlite3.connect(f"{index.as_uri()}?mode=ro&readonly_shm=1", uri=True, timeout=BUSY_SECONDS)) as c:
            for table, needed in NEEDED.items():
                if needed - {row[1] for row in c.execute(f"PRAGMA table_info({table})")}:
                    raise Unreadable(f"unexpected format: {table}")
            return [row for bank, start in since.items() for row in _matches(c, bank, start)]


def _matches(c: sqlite3.Connection, bank: Bank, since: float) -> Iterator[Row]:
    sender = re.compile(rf"[^@\s]+@(?:[a-z0-9-]+\.)*{re.escape(bank.domain)}", re.IGNORECASE)  # the whole address
    seen = set()
    for kind, words in zip(KINDS, (bank.notice, bank.bill)):
        if not words:
            continue
        sql = QUERY + " AND s.subject LIKE '%' || ? || '%'" * len(words)
        for id_, received, address in c.execute(sql, (since, bank.domain, *words)).fetchall():
            if isinstance(address, str) and sender.fullmatch(address) and id_ not in seen:
                seen.add(id_)
                yield Row(id_, bank.code, kind, _day(received), f"{id_}:{int(received)}")


def _day(received: Any) -> str:
    """SQLite keeps whatever was stored, so this may be text, or a number too large for a date."""
    try:
        return date.fromtimestamp(received).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        raise Unreadable("unexpected format: date_received") from None


def _bodies(folder: Path, ids: set[int]) -> dict[int, tuple[bool, Path]]:
    """Each message's file, and whether it is full: <id>.emlx, or <id>.partial.emlx (not fully downloaded). Names only.
    A folder that can't be listed is an error: its messages would count as missing."""

    def unlisted(e: OSError) -> None:
        if not isinstance(e, FileNotFoundError):  # gone since its parent was listed
            raise e

    found: dict[int, tuple[bool, Path]] = {}
    if not ids:
        return found
    for at, dirs, files in os.walk(folder, onerror=unlisted):
        dirs[:] = [d for d in dirs if d not in ("MailData", "Attachments")]
        for name in files:
            m = re.fullmatch(r"([0-9]+)(\.partial)?\.emlx", name)
            if m and (id_ := int(m[1])) in ids and not (id_ in found and found[id_][0]):
                found[id_] = (not m[2], Path(at, name))
        if len(found) == len(ids) and all(full for full, _ in found.values()):
            break
    return found


def _group(kind: str, rows: list[Row], bodies: dict[int, tuple[bool, Path]]) -> dict[str, Any]:
    mine = [r for r in rows if r.kind == kind]
    have = [("full" if bodies[r.id][0] else "partial") if r.id in bodies else "missing" for r in mine]
    return {
        "key": kind,
        "count": len(mine),
        "latest": max((r.day for r in mine), default=None),
        **{state: have.count(state) for state in ("full", "partial", "missing")},
    }
