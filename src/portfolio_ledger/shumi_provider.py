"""樞密院 Shumi 的 provider (DESIGN.md「樞密院 provider」): prints the JSON Shumi reads, from the database
opened read-only.

    uv run --project <Ledger> python -m portfolio_ledger.shumi_provider

Only percentages and alert titles leave this script: no amounts, prices or quantities (the same rule as
隱藏金額). Card-bill alerts are not sent; Shumi shows stocks.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
from decimal import Decimal
from pathlib import Path
from typing import Any

from . import repo
from .db import APP_DIR, MIGRATIONS, Db
from .models import TW_MARKETS
from .services import fmt, tracking
from .services.finance import MARKET_LABELS
from .services.ledger import Ledger

ZERO = Decimal(0)
# Alerts about stocks and currencies; bill/short/due/paid/fail (credit cards) stay in Ledger.
STOCK_ALERTS = {"day", "week", "low", "high", "review", "exdiv", "fx"}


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


def build(lg: Ledger) -> dict[str, Any]:
    v = lg._valuation()
    up_red = lg.settings()["up_color"] == "red"
    secs = v["secs"]

    events: list[dict[str, str]] = []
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
    rows: list[dict[str, Any]] = []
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

    note = "Ledger 開著時才會更新報價"  # the date is on the summary row
    return {"events": events, "panel": {"rows": rows, "empty": "沒有持股或自選股", "note": note}}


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
