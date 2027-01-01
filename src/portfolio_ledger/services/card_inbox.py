"""刷卡帶入 (DESIGN.md): the card notices in Apple Mail → 待確認刷卡 → expenses, once the user says so.

Nothing here knows one bank from another: see card_banks.py. Off unless switched on, and then Mail isn't touched at all."""

from __future__ import annotations

import logging
import sqlite3
import time
from datetime import date as Date
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .. import repo
from ..models import Account, CardCharge, CardNumber
from ..providers import apple_mail
from . import card_banks, card_mail, fmt
from .ledger import TAIPEI, EntryError, Ledger
from .quick import ParseError, format_command, parse

DAYS = 90  # how far back mail is read
LOOK_AGAIN = 1800  # seconds between looking for the files of mail not downloaded yet: that lists all of Mail's folders
TRY_AGAIN = ("partial", "failed")  # card_mails.status: nothing was read yet
BAD_NAME = "帳戶或分類的名稱會被認成別的，沒有記錄任何一筆；請先改帳戶或分類的名稱再試"
NO_SHOP = "(店名未提供)"
log = logging.getLogger(__name__)


# ── settings ──


def enabled(lg: Ledger) -> bool:
    return repo.get_setting(lg.db, "card_mail", "0") == "1"


def set_enabled(lg: Ledger, on: bool) -> None:
    with lg.db.write():
        repo.set_setting(lg.db, "card_mail", "1" if on else "0")
        if on and not repo.get_setting(lg.db, "card_mail_start", ""):  # kept when switched on again: no gap
            repo.set_setting(lg.db, "card_mail_start", _first_start(lg))
    lg.mail.update(status=None, at=None)


def _first_start(lg: Ledger) -> str:
    """Where a new card begins: the 1st of the month this was switched on."""
    return repo.get_setting(lg.db, "card_mail_start", "") or lg.today().replace(day=1).isoformat()


def _check_card(bank: str, last4: str) -> None:
    if bank not in {b.code for b in card_banks.BANKS}:
        raise EntryError("還不支援這家銀行")
    if not (isinstance(last4, str) and len(last4) == 4 and last4.isascii() and last4.isdigit()):
        raise EntryError("卡號後 4 碼要是 4 個數字")


def add_card(lg: Ledger, bank: str, last4: str) -> None:
    """One no mail has shown yet. One already there keeps its settings."""
    _check_card(bank, last4)
    with lg.db.write(now=True):
        if any((n.bank, n.last4) == (bank, last4) for n in repo.list_card_numbers(lg.db)):
            raise EntryError("這張卡已經在上面了，設定沒有改變")
        repo.save_card_number(lg.db, CardNumber(bank, last4, None, _first_start(lg)))


def save_card(lg: Ledger, bank: str, last4: str, account_id: int | None, start: str | None = None, ignored: bool = False) -> None:
    """start: None keeps what it was."""
    _check_card(bank, last4)
    with lg.db.write():
        old = next((n for n in repo.list_card_numbers(lg.db) if (n.bank, n.last4) == (bank, last4)), None)
        # The same as before is fine: it may have been archived since.
        if account_id is not None and account_id != (old and old.account_id) and account_id not in _accounts(lg):
            raise EntryError("要選台幣的信用卡帳戶")
        if start is None:
            start = old.start_date if old else _first_start(lg)
        try:
            start = Date.fromisoformat(start).isoformat()
        except (TypeError, ValueError):
            raise EntryError("開始日期要是 YYYY-MM-DD 格式") from None
        repo.save_card_number(lg.db, CardNumber(bank, last4, account_id, start, ignored))


def _accounts(lg: Ledger) -> dict[int, Account]:
    """What a card can stand for: the mail's amounts are in TWD."""
    return {a.id or 0: a for a in repo.list_accounts(lg.db) if a.type == "credit" and a.currency == "TWD"}


# ── reading the mail (its own thread, see poller.py) ──


def scan(lg: Ledger, root: Path | None = None, now: float | None = None, force: bool = False) -> bool:
    """Reads the notices not handled before; whether there is anything new to show. force: also look for mail that
    wasn't downloaded or couldn't be opened last time, however recently that was."""
    if not enabled(lg):
        return False
    now = time.time() if now is None else now
    versions = {b.code: b.version for b in card_banks.BANKS}
    had = repo.list_card_mails(lg.db)
    known = {ref for ref, m in had.items() if m["status"] not in TRY_AGAIN and m["version"] == versions.get(m["bank"])}
    again = force or now - lg.mail["looked"] >= LOOK_AGAIN
    if not again:
        known |= {ref for ref, m in had.items() if m["status"] in TRY_AGAIN} | lg.mail["waiting"]
    changed = False
    try:
        refs, found = apple_mail.find(root, _since(lg, now), known)
        if again:  # new mail alone doesn't put it off
            lg.mail["looked"] = now
            lg.mail["waiting"].clear()
        for f in found:
            if not enabled(lg):  # switched off meanwhile
                return False
            changed |= _take(lg, f, versions[f.bank], had.get(f.ref))
        gone = [ref for ref, m in had.items() if m["status"] != "ok" and ref not in refs]  # nothing left to do about those
        if gone:
            repo.drop_card_mails(lg.db, gone)
            changed = True
        status = "ok"
    except apple_mail.MailError as e:
        status = e.status
    if status != lg.mail["status"]:
        changed = True
        log.log(logging.INFO if status == "ok" else logging.WARNING, "card mail: %s", status)
    lg.mail.update(status=status, at=datetime.now(TAIPEI).strftime("%H:%M"))
    return changed


def _since(lg: Ledger, now: float) -> dict[card_banks.Bank, float]:
    """For each bank, when its earliest card begins; new cards begin at _first_start."""
    out = {}
    for b in card_banks.BANKS:
        starts = [n.start_date for n in repo.list_card_numbers(lg.db) if n.bank == b.code and not n.ignored]
        first = datetime.fromisoformat(min([*starts, _first_start(lg)])).replace(tzinfo=TAIPEI)
        out[b] = max(now - DAYS * 86400, first.timestamp())
    return out


def _take(lg: Ledger, f: apple_mail.Found, version: int, had: Any) -> bool:
    """One mail: its charges are saved together with the note that it was read. Whether anything changed."""
    missing = "partial"
    try:
        raw = apple_mail.read(f.path) if f.path else None
    except apple_mail.MailError:  # just this file: without access to Mail, find() would have said so
        raw, missing = None, "failed"
    message = card_mail.message_key(raw) if raw else ""
    twin = next(
        (m for m in repo.list_card_mails(lg.db).values() if message and m["status"] == "ok"
         and (m["bank"], m["message"], m["version"]) == (f.bank, message, version)), None,
    )  # fmt: skip
    charges: list[tuple] | None = None
    dismissed = False
    if twin:  # another copy, or it was moved. A copy that can't be read says nothing about this one
        status = "ok"
    elif raw is None or not f.full:
        if had and had["status"] == "ok":  # what an older parser read stays, without asking to record it by hand too
            lg.mail["waiting"].add(f.ref)
            return False
        status, message = missing, ""
    else:
        try:
            charges = _rows(f.bank, message, next(b for b in card_banks.BANKS if b.code == f.bank).parse(raw))
            status = "ok"
        except Exception as e:  # a parser's own mistake too: one mail must not stop the rest. Its text may quote the mail
            log.warning("card mail (%s): %s", f.bank, e if isinstance(e, card_mail.Unreadable) else type(e).__name__)
            status, charges = "unreadable", []  # its charges are to be recorded by hand: not from the list as well
            dismissed = any(
                m["dismissed"] and (m["bank"], m["message"], m["status"], m["version"]) == (f.bank, message, status, version)
                for m in repo.list_card_mails(lg.db).values()
            )  # it was moved
    if had and (had["status"], had["version"], had["message"]) == (status, version, message):
        return False
    repo.save_card_mail(lg.db, f.ref, f.bank, message, f.day, status, version, dismissed, charges, _first_start(lg))
    return True


def _rows(bank: str, message: str, charges: list[card_mail.Charge]) -> list[tuple]:
    """For repo.save_card_mail. Equal charges in one mail are numbered; the same charge in another mail is the same row,
    unless there is no time to tell them apart: then both are kept, and report() marks the later one."""
    seen: dict[tuple, int] = {}
    out = []
    for c in charges:
        key = (bank, c.last4, c.date, c.time, c.region, c.currency, format(c.amount.normalize(), "f"), c.merchant)
        again = (*key, c.refund)
        seen[again] = seen.get(again, -1) + 1
        out.append((*key, c.category, int(c.refund), seen[again], "" if c.time else message))
    return out


# ── the list ──


def _listed(lg: Ledger) -> tuple[list[tuple[CardCharge, Account]], list[CardCharge]]:
    """Charges not recorded yet, skipped ones included, from their card's start on: with the account they go to, and
    those of cards without one. One that its mails no longer have since they were read anew isn't waiting."""
    numbers = {(n.bank, n.last4): n for n in repo.list_card_numbers(lg.db)}
    accounts = _accounts(lg)
    ready, unlinked = [], []
    for c in repo.list_card_charges(lg.db) if enabled(lg) else []:
        n = numbers[c.bank, c.last4]
        if c.tx_id is not None or n.ignored or c.date < n.start_date or not (c.sources or c.skipped):
            continue
        if account := accounts.get(n.account_id or 0):
            ready.append((c, account))
        elif not c.skipped:
            unlinked.append(c)
    return ready, unlinked


def pending_ids(lg: Ledger) -> list[int]:
    with lg.db.lock:
        return [c.id for c, _ in _listed(lg)[0] if not c.skipped]


def _blocked(lg: Ledger, c: CardCharge) -> str | None:
    """Why it can't be recorded from here."""
    if c.currency != "TWD":
        return "不是台幣，請自己記"
    if c.amount == 0:
        return "0 元，不用記"
    if c.amount < 0 or c.refund:
        return "退款，請自己記"
    if c.date > lg.today().isoformat():
        return "日期還沒到"
    return None


def _note(c: CardCharge) -> str:
    return c.merchant or f"{c.category or '刷卡'}{NO_SHOP}"


def _money(c: CardCharge) -> str:
    if c.currency == "TWD":
        return fmt.money(c.amount) if c.amount == c.amount.to_integral_value() else f"{c.amount:,.2f}"  # type: ignore[return-value]
    return f"{c.currency} {fmt.money(c.amount, c.currency)}" if c.currency else f"{c.amount:,f}".replace("-", "−")


def _same(c: CardCharge) -> tuple:
    return c.bank, c.last4, c.date, c.currency, c.amount, c.merchant, c.refund, c.seq


def _told_apart(c: CardCharge) -> tuple:
    """What a charge still has in common with itself after another parser version, or another mail, names it differently.
    Without a time only the same mail says so. Two in one mail, as last read, are two charges all the same."""
    return c.bank, c.last4, c.date, c.time or c.mail, c.amount


def _may_be(c: CardCharge, o: CardCharge) -> bool:
    """Whether o, alike as _told_apart says, may be c told differently. Two in one mail are two; so are a charge and its
    refund, unless o is gone: then c may be what the newer parser makes of it."""
    return o.id != c.id and not o.sources & c.sources and (o.refund == c.refund or not o.sources)


def _of_refund(c: CardCharge) -> tuple:
    """What a charge has in common with the notice of its refund. Without a time, the shop has to be the same as well."""
    return c.bank, c.last4, c.date, c.time or c.merchant, c.amount


def report(lg: Ledger) -> dict[str, Any]:
    """Everything the 待確認刷卡 card and the settings show."""
    with lg.db.lock:
        ready, unlinked = _listed(lg)
        everything = repo.list_card_charges(lg.db)
        from_mail = {c.tx_id for c in everything}
        # An expense that came from another charge can't be this one.
        spent = {(t.account_id, -t.amount, t.date) for t in repo.list_txs(lg.db) if t.kind == "expense" and t.id not in from_mail}
        handled: dict[tuple, list[CardCharge]] = {}
        for c in everything:
            if c.recorded or c.skipped:
                handled.setdefault(_told_apart(c), []).append(c)
        waiting: dict[tuple, list[CardCharge]] = {}
        for c, _ in ready:
            if not (c.recorded or c.skipped):
                waiting.setdefault(_told_apart(c), []).append(c)
        refunded = {_of_refund(c) for c in everything if c.refund and c.sources}
        first_of: dict[tuple, int] = {}  # without a time the same charge may have come in two mails
        for c in everything:
            if not c.time and (c.sources or c.recorded or c.skipped):
                first_of[_same(c)] = min(c.id, first_of.get(_same(c), c.id))

        def item(c: CardCharge, a: Account) -> dict[str, Any]:
            day = Date.fromisoformat(c.date)
            doubts = []
            twins = [o for o in handled.get(_told_apart(c), []) if _may_be(c, o)]
            near = ((a.id, c.amount, (day + timedelta(days=n)).isoformat()) for n in (-1, 0, 1))
            if any(o.recorded for o in twins) or any(x in spent for x in near):
                doubts.append("可能已記過")
            if any(o.id < c.id and _may_be(c, o) for o in waiting.get(_told_apart(c), [])) or (not c.time and first_of[_same(c)] != c.id):
                doubts.append("可能重複")
            if any(not o.recorded for o in twins):
                doubts.append("可能略過過")
            if not c.refund and _of_refund(c) in refunded:
                doubts.append("可能有退款")
            if c.recorded:
                doubts.append("記過又刪除")
            plain = ["海外，金額可能不同"] if c.region not in ("", "TW") else []
            if not c.merchant:
                plain.append("店名未提供")
            blocked = _blocked(lg, c)
            guess = lg._guess_category(_note(c), "expense", set()) if not blocked else None
            return {
                "id": c.id, "date": c.date, "name": c.merchant or c.category or "刷卡", "account": a.name, "account_id": a.id, "amount": _money(c),
                "category_id": guess.id if guess else None, "blocked": blocked,
                "tags": [{"text": t, "warn": True} for t in doubts] + [{"text": t, "warn": False} for t in plain],
                "checked": guess is not None and not doubts,
            }  # fmt: skip

        counts: dict[tuple[str, str], int] = {}
        for c in unlinked:
            counts[c.bank, c.last4] = counts.get((c.bank, c.last4), 0) + 1
        problems: dict[tuple[str, str], dict[str, str]] = {}
        refs: dict[tuple[str, str], list[str]] = {}
        for m in repo.list_card_mails(lg.db).values() if enabled(lg) else []:
            if m["status"] != "ok" and not m["dismissed"]:
                problems.setdefault((m["bank"], m["status"]), {})[m["message"] or m["ref"]] = m["day"]  # copies count once
                refs.setdefault((m["bank"], m["status"]), []).append(m["ref"])
        name = card_banks.bank_name
        return {
            "enabled": enabled(lg),
            "status": lg.mail["status"],  # None: not read yet
            "read_at": lg.mail["at"],
            "banks": [{"code": b.code, "name": b.name} for b in card_banks.BANKS],
            "items": [item(c, a) for c, a in ready if not c.skipped],
            "skipped": [item(c, a) for c, a in ready if c.skipped],
            "unlinked": [{"bank": name(b), "last4": last4, "count": n} for (b, last4), n in counts.items()],
            "problems": [
                {"bank": b, "bank_name": name(b), "status": status, "days": sorted(days.values()), "refs": refs[b, status]}
                for (b, status), days in sorted(problems.items())
            ],
            "cards": [
                {"bank": n.bank, "bank_name": name(n.bank), "last4": n.last4, "account_id": n.account_id, "start": n.start_date,
                 "ignored": n.ignored}
                for n in repo.list_card_numbers(lg.db)
            ],
        }  # fmt: skip


# ── what the user does with it ──


def record(lg: Ledger, items: list[dict[str, Any]]) -> int:
    """Each {id, category_id, account_id} as an expense, through the same command line as 記一筆: all of them or none.
    account_id: the one that was on screen. One already recorded is left alone, so pressing twice adds nothing; returns
    how many were added."""
    try:
        return _record(lg, {i["id"]: (i.get("category_id"), i.get("account_id")) for i in items})
    except sqlite3.OperationalError as e:
        if e.sqlite_errorcode & 0xFF not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise
        raise EntryError("另一個帳本正在寫入，沒有記錄任何一筆，請稍後再試") from None


def _record(lg: Ledger, picks: dict[int, tuple[int | None, int | None]]) -> int:
    added = 0
    with lg._lock, lg.db.write(now=True):  # in this order, as Ledger.commit does; now: another copy of the app may record it too
        ready = {c.id: (c, a) for c, a in _listed(lg)[0] if not c.skipped}
        done = {c.id for c in repo.list_card_charges(lg.db) if c.tx_id is not None}
        cats = {c.id: c for c in repo.list_categories(lg.db, "expense") if not c.archived}
        for id_, (cat_id, account_id) in picks.items():
            if id_ in done:
                continue
            if id_ not in ready:
                raise EntryError("清單已經變了，沒有記錄任何一筆，請再看一次")
            charge, account = ready[id_]
            if account_id != account.id:
                raise EntryError("有一張卡改記到別的帳戶了，沒有記錄任何一筆，請再看一次")
            if why := _blocked(lg, charge):
                raise EntryError(f"有一筆不能從這裡記：{why}")
            if cat_id not in cats:
                raise EntryError("有一筆還沒選分類")
            note, category = _note(charge), cats[cat_id].name
            line = format_command("expense", amount=charge.amount, category=category, date=charge.date, account=account.name, note=note)
            try:  # what commit would say about a name quotes it
                lg._pick_account(parse(line, lg.today()), None)
            except (ParseError, EntryError):
                raise EntryError(BAD_NAME) from None
            tx_id = lg.commit(line)
            t = repo.get_tx(lg.db, tx_id)
            # A name saved before names were checked can read back as another one.
            if t is None or (t.account_id, t.category_id, t.date, t.amount, t.note) != (account.id, cat_id, charge.date, -charge.amount, note):
                raise EntryError(BAD_NAME)
            repo.link_card_charge(lg.db, id_, tx_id)
            added += 1
    return added


def skip(lg: Ledger, ids: list[int]) -> int:
    return repo.skip_card_charges(lg.db, ids, True)


def restore(lg: Ledger, ids: list[int]) -> int:
    with lg.db.write(now=True):
        if any(c.id in ids and c.skipped and not c.sources for c in repo.list_card_charges(lg.db)):
            raise EntryError("通知重讀後已經沒有這筆，不能復原；要記的話請自己記")
        return repo.skip_card_charges(lg.db, ids, False)


def dismiss_problems(lg: Ledger, status: str, refs: list[str]) -> None:
    """refs: the ones that were on screen."""
    repo.dismiss_card_mails(lg.db, status, refs)
