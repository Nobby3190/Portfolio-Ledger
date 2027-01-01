"""樞密院 Shumi 的 provider (DESIGN.md「樞密院 provider」): prints the JSON Shumi reads, from the database
opened read-only.

    uv run --project <Ledger> python -m portfolio_ledger.shumi_provider

The only amount that leaves this script is this month's change in 總資產, in the panel. Events, which
pop up on their own, never carry an amount; the stock rows are percentages. Card-bill alerts are not sent,
but the recurring rules (card autopay included) are announced the day before and once posted, and card charges
waiting for the user (刷卡帶入) as a number only.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from . import repo
from .db import APP_DIR, MIGRATIONS, Db
from .models import TW_MARKETS
from .services import card_inbox, fmt, recurring, tracking
from .services.finance import MARKET_LABELS
from .services.ledger import Ledger
from .services.quick import parse

ZERO = Decimal(0)
# Alerts about stocks and currencies; bill/short/due/paid/fail (credit cards) stay in Ledger.
STOCK_ALERTS = {"day", "week", "low", "high", "review", "exdiv", "fx"}
ACTION_NAMES = {"income": "收入", "expense": "支出", "transfer": "轉帳", "repay": "還款", "dca": "定期定額"}


class VersionMismatch(Exception):
    pass


class ReadOnlyDb(Db):
    """The app's database opened with SQLite's mode=ro: no migrations, no WAL switch, and any write
    the services might try fails instead of touching the file."""

    def __init__(self, path: Path) -> None:
        if not path.exists():
            raise FileNotFoundError(f"找不到 Ledger 的資料庫：{path}")
        self.path = path
        self.conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.version = 0
        self.txs = None
        self._depth = 0
        have = self.conn.execute("PRAGMA user_version").fetchone()[0]
        want = max(int(f.name.split("_", 1)[0]) for f in MIGRATIONS.glob("*.sql"))
        if have != want:
            raise VersionMismatch(f"Ledger 版本不符（資料庫 {have}，程式 {want}）：先開一次 Ledger 或更新程式")


def _pct(change: Decimal, base: Decimal) -> str | None:
    return fmt.pct(change, base) if base else None


def _tone(change: Decimal | None, up_red: bool) -> str:
    if not change:
        return "normal"
    return "red" if (change > 0) == up_red else "green"


def _market(code: str) -> str:
    return MARKET_LABELS.get(code, "海外股")


def _rule_title(lg: Ledger, line: str) -> str:
    """A rule's name, without its amount. Not recurring.rows(): its preview may try to write."""
    cmd = parse(line, lg.today())
    if cmd.action == "repay":  # 還 @卡 @銀行: the note alone does not say which card
        return f"{cmd.account} {cmd.note or ACTION_NAMES['repay']}"
    fallback = f"{ACTION_NAMES.get(cmd.action, cmd.action)} {cmd.symbol or ''}".strip()
    return cmd.note or cmd.category or fallback


def _recurring_events(lg: Ledger, v: dict[str, Any]) -> list[dict[str, str]]:
    """週期性收支: what posted in the last 2 days and what falls due tomorrow. Both windows are shorter
    than the 3 days Shumi remembers an event, so neither pops up twice."""
    rules = {r.id: r for r in repo.list_recurring(lg.db)}
    events: list[dict[str, str]] = []

    # One per rule and date (a 轉帳 or 還款 has two legs). The date floor keeps an edited old posting,
    # whose rows are written anew, from being announced again.
    floor = (lg.today() - timedelta(days=35)).isoformat()
    posted = lg.db.query(
        "SELECT DISTINCT recurring_id, date FROM transactions WHERE recurring_id IS NOT NULL"
        " AND created_at >= datetime('now', '-2 days') AND date >= ? ORDER BY date, recurring_id",
        (floor,),
    )
    for p in posted:
        if rule := rules.get(p["recurring_id"]):
            events.append({"id": f"rec:{rule.id}:{p['date']}", "lead": "Ledger",
                           "text": f"{_rule_title(lg, rule.line)} 已入帳"})  # fmt: skip

    tomorrow = lg.today() + timedelta(days=1)
    day = tomorrow.isoformat()
    nothing_due = {c.rule_id for c in tracking.card_targets(lg, v) if c.pay_date == day and c.due <= ZERO}
    for rule in rules.values():
        if not rule.active or rule.id in nothing_due or day not in recurring.due_dates(rule, tomorrow):
            continue
        verb = "入帳" if parse(rule.line, lg.today()).action == "income" else "扣款"
        events.append({"id": f"soon:{rule.id}:{day}", "lead": "Ledger",
                       "text": f"明天{verb}：{_rule_title(lg, rule.line)}"})  # fmt: skip
    return events


def _month_row(lg: Ledger, v: dict[str, Any], up_red: bool) -> dict[str, Any] | None:
    """This month's change in 總資產 (never the total itself), from the same base as the app's 總資產 card
    (NetWorthChanges): the last snapshot before the 1st, else the month's first one, named in the title."""
    today = lg.today().isoformat()
    start = f"{today[:7]}-01"
    history = repo.list_snapshots(lg.db)
    before = [p for p in history if p[0] < start]
    base = before[-1] if before else next((p for p in history if p[0] >= start), None)
    if not base or base[0] >= today:
        return None
    date, value = base
    change = v["total"] - value
    status = fmt.money(change, signed=True)
    if value > 0:
        status += f"（{fmt.pct(change, value)}）"
    title = "本月資產變動" if before else f"資產變動（{int(date[5:7])}/{int(date[8:])} 起）"
    return {"id": "month", "title": title, "status": status, "tone": _tone(change, up_red), "tap": True,
            "plain": True}  # fmt: skip


def build(lg: Ledger) -> dict[str, Any]:
    v = lg._valuation()
    up_red = lg.settings()["up_color"] == "red"
    secs = v["secs"]

    events = _recurring_events(lg, v)  # first: Shumi only reads the first 20
    if waiting := card_inbox.pending_ids(lg):  # the newest one's id: announced again only when another comes in
        events.append({"id": f"cards:{max(waiting)}", "lead": "Ledger", "text": f"{len(waiting)} 筆刷卡待確認"})
    for a in tracking.alerts_report(lg)["items"]:
        if a["key"].split(":", 1)[0] in STOCK_ALERTS:
            events.append({"id": a["key"], "lead": "Ledger", "text": a["title"]})

    # 收盤摘要: per market, the holdings' day change weighted by value; once per close date
    markets: dict[str, dict[str, Any]] = {}
    for h in v["open"]:
        sec = secs.get(h["symbol"])
        if sec is None or sec.last_date is None:
            continue
        label = "台股" if sec.market in TW_MARKETS else _market(sec.market)
        m = markets.setdefault(label, {"change": ZERO, "value": ZERO, "date": sec.last_date})
        m["change"] += h["day_change_twd"]
        m["value"] += h["value_twd"]
        m["date"] = max(m["date"], sec.last_date)
    for label, m in markets.items():
        pct = _pct(m["change"], m["value"] - m["change"])
        if pct is not None:
            events.append({"id": f"close:{label}:{m['date']}", "lead": "Ledger", "text": f"{label}收盤・持股 {pct}"})

    # The tab is a table (DESIGN.md「樞密院 provider」): a summary row, then 持股 and 自選股 sections with
    # one line per stock and right-aligned 今日／一週 columns.
    month = _month_row(lg, v, up_red) if v["txs"] else None
    rows: list[dict[str, Any]] = [month] if month else []
    holdings_value = sum((h["value_twd"] for h in v["open"]), ZERO)
    total_pct = _pct(v["day_change"], holdings_value - v["day_change"])
    if total_pct is not None:
        # No background; the date is the latest close among the holdings (yyyy-MM-dd), then each market
        held_dates = [m["date"] for m in markets.values()]
        parts = [f"{max(held_dates)} 收盤"] if held_dates else []
        for label in sorted(markets, key=lambda x: (x != "台股", x)):
            m = markets[label]
            if (pct := _pct(m["change"], m["value"] - m["change"])) is not None:
                parts.append(f"{label} {pct}")
        rows.append({"id": "today", "title": "持股今日", "subtitle": " · ".join(parts) or None,
                     "status": total_pct, "tone": _tone(v["day_change"], up_red), "tap": True, "plain": True})  # fmt: skip

    def header(key: str, title: str) -> dict[str, Any]:
        return {"id": f"h-{key}", "title": title, "header": True, "cells": [{"text": "今日"}, {"text": "一週"}]}

    def row(symbol: str, name: str) -> dict[str, Any] | None:
        sec = secs.get(symbol) or repo.get_security(lg.db, symbol)
        if sec is None:
            return None
        close = sec.last_close
        day = close - sec.prev_close if close is not None and sec.prev_close else None
        week = tracking.week_ago(lg, symbol, sec.last_date) if sec.last_date else None
        week_change = close - week if close is not None and week else None
        return {
            "id": symbol, "title": f"{symbol} {name}" if name != symbol else symbol, "tap": True,
            "cells": [
                {"text": fmt.pct(day, sec.prev_close) if day is not None else "—", "tone": _tone(day, up_red)},
                {"text": fmt.pct(week_change, week) if week_change is not None else "—", "tone": _tone(week_change, up_red)},
            ],
        }  # fmt: skip

    held_rows = [r for h in sorted(v["open"], key=lambda h: h["value_twd"], reverse=True) if (r := row(h["symbol"], h["name"]))]
    held = {h["symbol"] for h in v["open"]}
    watch_rows = [r for w in tracking.watchlist(lg) if w["symbol"] not in held and (r := row(w["symbol"], w["name"]))]
    if held_rows:
        rows += [header("held", "持股"), *held_rows]
    if watch_rows:
        rows += [header("watch", "自選股"), *watch_rows]

    return {"events": events, "panel": {"rows": rows, "empty": "沒有持股或自選股"}}


def main() -> int:
    try:
        lg = Ledger(ReadOnlyDb(APP_DIR / "data.db"))
        out = build(lg)
    except (FileNotFoundError, VersionMismatch) as e:
        print(e, file=sys.stderr)
        return 1
    except sqlite3.OperationalError as e:
        print(f"讀不了 Ledger 的資料庫：{e}", file=sys.stderr)
        return 1
    json.dump(out, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
