"""收支 (monthly income/expense, budgets), 規劃 (life plans, goals, rebalancing, FIRE) and 健檢."""

from __future__ import annotations

import calendar
import json
import re
import unicodedata
from datetime import date as Date
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from .. import repo
from ..models import LIFE_PLAN_KINDS, PLAN_SCOPES, Category, LifePlan, Recurring, Tx
from . import advisor, dividends, fmt, planner, quick

if TYPE_CHECKING:
    from .ledger import Ledger

ZERO = Decimal(0)
DEFAULT_TARGETS = {"股票": 70, "債券": 20, "現金": 10}
DEFAULT_PLAN = {"current": "", "monthly": "", "return": "6", "inflation": "2", "spend": "", "withdrawal": "4"}


class FinanceError(ValueError):
    pass


shift_month = planner.shift_month


def _twd(t: Tx) -> Decimal:
    return abs(t.amount) * (t.fx_rate if t.fx_rate is not None else Decimal(1))


def _flows(lg: Ledger) -> dict[str, dict[str, dict[int | None, Decimal]]]:
    """month -> kind (income/expense) -> category id -> TWD. The month is the bill's for card charges
    when the setting says so (Ledger.statement_days)."""
    days = lg.statement_days()
    out: dict[str, dict[str, dict[int | None, Decimal]]] = {}
    for t in repo.list_txs(lg.db):
        if t.kind not in ("income", "expense"):
            continue
        cats = out.setdefault(lg.flow_month(t, days), {"income": {}, "expense": {}})[t.kind]
        cats[t.category_id] = cats.get(t.category_id, ZERO) + _twd(t)
    return out


def _sum(flows: dict, month: str, kind: str) -> Decimal:
    return sum(flows.get(month, {}).get(kind, {}).values(), ZERO)


def _tree(cats: list[Category], kind: str) -> list[tuple[Category, list[Category]]]:
    """Top-level categories of a kind, each with its subcategories (子類別, one level)."""
    tops = [c for c in cats if c.kind == kind and c.parent_id is None]
    ids = {c.id for c in tops}
    # A subcategory whose parent is gone (or is itself nested) is shown on its own.
    tops += [c for c in cats if c.kind == kind and c.parent_id is not None and c.parent_id not in ids]
    kids: dict[int | None, list[Category]] = {}
    for c in cats:
        if c.kind == kind and c.parent_id in ids:
            kids.setdefault(c.parent_id, []).append(c)
    return [(t, kids.get(t.id, [])) for t in tops]


def _rollup(amounts: dict[int | None, Decimal], top: Category, kids: list[Category]) -> Decimal:
    return amounts.get(top.id, ZERO) + sum((amounts.get(k.id, ZERO) for k in kids), ZERO)


# ── 收支 ────────────────────────────────────────────────────────────────


def month_report(lg: Ledger, month: str | None = None) -> dict[str, Any]:
    today = lg.today()
    this_month = today.isoformat()[:7]
    month = month or this_month
    if len(month) != 7 or month[4] != "-":
        raise FinanceError("月份格式要是 YYYY-MM")
    # Future months can be opened (to look ahead and set budgets) up to December, or next month in December.
    latest = max(f"{today.year}-12", shift_month(this_month, 1))
    if month > latest:
        raise FinanceError(f"最遠只能看到 {latest[:4]} 年 {int(latest[5:])} 月")
    flows = _flows(lg)
    income, expense = _sum(flows, month, "income"), _sum(flows, month, "expense")
    # A month still to come shows its budget, unless a card charge already counts in it (by bill month).
    future = month > this_month and not (income or expense)
    net = income - expense
    prev = shift_month(month, -1)

    cats = repo.list_categories(lg.db)
    spent = flows.get(month, {}).get("expense", {})
    last = flows.get(prev, {}).get("expense", {})

    def row(c: Category, s: Decimal, l: Decimal, whole: Decimal) -> dict[str, Any]:
        return {
            "id": c.id,
            "name": c.name,
            "spent": fmt.money(s),
            "budget": fmt.money(c.budget) if c.budget else None,
            "budget_raw": f"{c.budget.normalize():f}" if c.budget else "",
            "budget_ratio": float(s / c.budget) if c.budget else None,
            "share": float(s / whole) if whole else 0.0,
            "last": fmt.money(l) if l else None,
            "delta": fmt.money(s - l, signed=True) if l or s else None,
            "delta_sign": fmt.sign(s - l),
            "raw": s,
        }

    rows = []
    for top, kids in _tree(cats, "expense"):
        total = _rollup(spent, top, kids)
        if top.archived and not total:
            continue
        r = row(top, total, _rollup(last, top, kids), expense)
        if kids:
            parts = [row(k, spent.get(k.id, ZERO), last.get(k.id, ZERO), total) for k in kids if spent.get(k.id) or not k.archived]
            own = spent.get(top.id, ZERO)
            if own:  # spent on 消費 itself, not on any of its subcategories
                parts.append({**row(top, own, last.get(top.id, ZERO), total), "name": f"{top.name}（未細分）",
                              "own": True, "budget": None, "budget_raw": "", "budget_ratio": None})  # fmt: skip
            parts.sort(key=lambda x: (-x["raw"], x["name"]))
            for x in parts:
                x.pop("raw")
            r["children"] = parts
        rows.append(r)
    rows.sort(key=lambda r: (-r["raw"], r["name"]))
    for r in rows:
        r.pop("raw")
    earned = flows.get(month, {}).get("income", {})
    income_rows = [
        {"name": top.name, "amount": fmt.money(_rollup(earned, top, kids))}
        for top, kids in _tree(cats, "income")
        if _rollup(earned, top, kids)
    ]

    total_setting = repo.get_setting(lg.db, "budget_total", "")
    # Without a total, add up the top-level budgets: a 消費 budget already covers its subcategories.
    tops = [t for t, _ in _tree(cats, "expense")]
    budget = Decimal(total_setting) if total_setting else sum((c.budget for c in tops if c.budget), ZERO) or None
    days_left = None
    if future:
        pass  # nothing spent yet; the whole budget is left
    elif month == this_month:
        days_left = calendar.monthrange(today.year, today.month)[1] - today.day + 1
    left = budget - expense if budget else None

    def point(m: str) -> dict[str, Any]:
        inc, exp = _sum(flows, m, "income"), _sum(flows, m, "expense")
        return {"month": m, "label": f"{int(m[5:])} 月", "income": float(inc), "expense": float(exp),
                "income_s": fmt.money(inc), "expense_s": fmt.money(exp), "future": m > this_month and not (inc or exp)}  # fmt: skip

    # The chart never runs into the future; the tabs add the months still to come this year.
    anchor = min(month, this_month)
    trend = [point(shift_month(anchor, -i)) for i in range(5, -1, -1)]
    tabs = list(trend)
    if anchor == this_month:
        m = shift_month(this_month, 1)
        while m <= latest:
            tabs.append(point(m))
            m = shift_month(m, 1)

    return {
        "month": month,
        "label": f"{month[:4]} 年 {int(month[5:])} 月",
        "prev": prev,
        "next": shift_month(month, 1) if month < latest else None,
        "is_current": month == this_month,
        "is_future": future,
        "income": fmt.money(income),
        "expense": fmt.money(expense),
        "net": fmt.money(net, signed=True),
        "net_sign": fmt.sign(net),
        "savings_rate": fmt.pct(net, income) if income else None,
        "budget": fmt.money(budget) if budget else None,
        "budget_total_setting": total_setting,
        "budget_ratio": float(expense / budget) if budget else None,
        "budget_left": fmt.money(left) if left is not None else None,
        "over": left is not None and left < 0,
        "days_left": days_left,
        "per_day": fmt.money(left / days_left) if left is not None and left > 0 and days_left else None,
        "categories": rows,
        "income_categories": income_rows,
        "trend": trend,
        "tabs": tabs,
        "has_data": bool(income or expense),
    }


def year_report(lg: Ledger, year: str | int | None = None) -> dict[str, Any]:
    """The 收支 view's 年 mode: a year's totals against last year, its months, categories and net worth."""
    today = lg.today()
    try:
        y = int(year) if year else today.year
    except ValueError:
        raise FinanceError("年份要是數字") from None
    if not 1900 <= y <= today.year:
        raise FinanceError(f"只能看到 {today.year} 年")
    flows = _flows(lg)
    this_month = today.isoformat()[:7]

    elapsed = today.month if y == today.year else 12  # months the averages are over

    def months(yy: int, upto: int = 12) -> list[str]:
        return [f"{yy:04d}-{m:02d}" for m in range(1, upto + 1)]

    def total(yy: int, kind: str, upto: int = 12) -> Decimal:
        return sum((_sum(flows, m, kind) for m in months(yy, upto)), ZERO)

    def by_cat(yy: int, kind: str, upto: int = 12) -> dict[int | None, Decimal]:
        out: dict[int | None, Decimal] = {}
        for m in months(yy, upto):
            for cid, x in flows.get(m, {}).get(kind, {}).items():
                out[cid] = out.get(cid, ZERO) + x
        return out

    # This year is compared with the same months of last year (Jan–Oct against Jan–Oct).
    income, expense = total(y, "income"), total(y, "expense")
    last_income, last_expense = total(y - 1, "income", elapsed), total(y - 1, "expense", elapsed)
    net, last_net = income - expense, last_income - last_expense

    def change(now: Decimal, before: Decimal) -> dict[str, Any] | None:
        if not before:
            return None
        return {"delta": fmt.money(now - before, signed=True), "pct": fmt.pct(now - before, before), "sign": fmt.sign(now - before)}

    spent, before = by_cat(y, "expense"), by_cat(y - 1, "expense", elapsed)
    cats = repo.list_categories(lg.db)

    def yrow(c: Category, x: Decimal, l: Decimal, whole: Decimal) -> dict[str, Any]:
        budget = c.budget * 12 if c.budget else None
        return {
            "id": c.id, "name": c.name, "amount": fmt.money(x), "share": float(x / whole) if whole else 0.0,
            "per_month": fmt.money(x / elapsed), "last": fmt.money(l) if l else None,
            "delta": fmt.money(x - l, signed=True) if l else None, "delta_sign": fmt.sign(x - l),
            "budget": fmt.money(budget) if budget else None, "budget_ratio": float(x / budget) if budget else None,
            "raw": x,
        }  # fmt: skip

    rows = []
    for top, kids in _tree(cats, "expense"):
        x, l = _rollup(spent, top, kids), _rollup(before, top, kids)
        if not x and not l:
            continue
        r = yrow(top, x, l, expense)
        if kids:
            parts = [yrow(k, spent.get(k.id, ZERO), before.get(k.id, ZERO), x) for k in kids]
            if spent.get(top.id) or before.get(top.id):
                parts.append({**yrow(top, spent.get(top.id, ZERO), before.get(top.id, ZERO), x),
                              "name": f"{top.name}（未細分）", "own": True, "budget": None, "budget_ratio": None})  # fmt: skip
            parts = [p for p in parts if p["raw"] or p["last"]]
            parts.sort(key=lambda p: (-p["raw"], p["name"]))
            for p in parts:
                p.pop("raw")
            r["children"] = parts
        rows.append(r)
    rows.sort(key=lambda r: (-r["raw"], r["name"]))
    for r in rows:
        r.pop("raw")
    earned = by_cat(y, "income")
    income_rows = []
    for top, kids in _tree(cats, "income"):
        got = _rollup(earned, top, kids)
        if got:
            income_rows.append({"name": top.name, "amount": fmt.money(got), "share": float(got / income) if income else 0.0})

    trend = []
    for m in months(y):
        inc, exp = _sum(flows, m, "income"), _sum(flows, m, "expense")
        trend.append({"month": m, "label": f"{int(m[5:])} 月", "income": float(inc), "expense": float(exp),
                      "income_s": fmt.money(inc), "expense_s": fmt.money(exp), "future": m > this_month})  # fmt: skip

    snaps = repo.list_snapshots(lg.db)
    first_day, last_day = f"{y}-01-01", f"{y}-12-31"
    start = next((x for d, x in reversed(snaps) if d < first_day), None)
    if start is None:
        start = next((x for d, x in snaps if first_day <= d <= last_day), None)
    end = next((x for d, x in reversed(snaps) if d <= last_day), None)
    worth = None
    if start is not None and end is not None:
        worth = {"start": fmt.money(start), "end": fmt.money(end), "change": fmt.money(end - start, signed=True),
                 "pct": fmt.pct(end - start, start) if start > 0 else None, "sign": fmt.sign(end - start)}  # fmt: skip

    # Not next year's: a December charge on January's bill would add a tab that cannot be opened yet.
    years = sorted({int(m[:4]) for m in flows if int(m[:4]) <= today.year} | {today.year})
    return {
        "year": y,
        "label": f"{y} 年",
        "is_current": y == today.year,
        "elapsed": elapsed,
        "income": fmt.money(income),
        "expense": fmt.money(expense),
        "net": fmt.money(net, signed=True),
        "net_sign": fmt.sign(net),
        "savings_rate": fmt.pct(net, income) if income else None,
        "per_month": fmt.money(expense / elapsed),
        "compare_label": f"比 {y - 1} 年" if elapsed == 12 else f"比 {y - 1} 年 1–{elapsed} 月",
        "vs_last": {
            "income": change(income, last_income),
            "expense": change(expense, last_expense),
            "net": change(net, last_net) if last_net else None,
            "savings_rate": fmt.pct(last_net, last_income) if last_income else None,
        },
        "categories": rows,
        "income_categories": income_rows,
        "trend": trend,
        "worth": worth,
        "tabs": [{"year": yy, "label": f"{yy}", "expense": fmt.money(total(yy, "expense"))} for yy in years],
        "has_data": bool(income or expense),
    }


def set_budget(lg: Ledger, category_id: int, amount: str) -> None:
    if repo.get_category(lg.db, category_id) is None:
        raise FinanceError("找不到這個分類")
    repo.set_category_budget(lg.db, category_id, _amount(amount, "預算"))


# The tones a category can be given by hand (DESIGN.md「管理分類」); each theme defines --tone-<name>.
CATEGORY_COLORS = ("indigo", "sky", "teal", "plum", "sand", "rose", "ocean", "stone")


def _hex_color(text: str) -> str | None:
    """A typed colour code as '#rrggbb', or None if it isn't one. parseHex in lib/color.ts is the same rule."""
    m = re.fullmatch(r"[ \t\r\n]*#?([0-9a-f]{3}|[0-9a-f]{6})[ \t\r\n]*", unicodedata.normalize("NFKC", str(text)).lower())
    if m is None:
        return None
    code = m[1]
    return "#" + (code if len(code) == 6 else "".join(ch * 2 for ch in code))


def _category_name(lg: Ledger, name: str, kind: str, skip: int | None = None) -> str:
    """A new or changed category name, checked: one word of a quick command, not taken in its kind."""
    name = unicodedata.normalize("NFKC", name).strip()
    if not name:
        raise FinanceError("分類名稱不能空白")
    # A category is one word of a quick command (支出 120 餐飲 @台新 # 午餐), so it must read back as one.
    try:
        ok = quick.parse(f"支出 1 {name}", lg.today()).category == name
    except quick.ParseError:
        ok = False
    if not ok:
        raise FinanceError("分類名稱要是一個詞：不能有空白、不能是數字或日期，也不能用 @ 或 # 開頭")
    if any(x.name == name for x in repo.list_categories(lg.db, kind) if x.id != skip):
        raise FinanceError(f"已經有「{name}」這個分類")
    return name


def _rules_using(lg: Ledger, c: Category) -> list[tuple[Recurring, str]]:
    """Recurring rules that file under a category, each with the word in its line that names it."""
    out = []
    for r in repo.list_recurring(lg.db):
        try:
            cmd = quick.parse(r.line, lg.today())
        except quick.ParseError:
            continue
        if cmd.action != c.kind or not cmd.category:
            continue
        cat, _ = lg._resolve_category(cmd.category, cmd.action)
        if cat is not None and cat.id == c.id:
            out.append((r, cmd.category))
    return out


def _get_category(lg: Ledger, category_id: int) -> Category:
    c = repo.get_category(lg.db, category_id)
    if c is None:
        raise FinanceError("找不到這個分類")
    return c


def add_category(lg: Ledger, kind: str, name: str) -> int:
    if kind not in ("income", "expense"):
        raise FinanceError("分類要是收入或支出")
    return repo.add_category(lg.db, _category_name(lg, name, kind), kind)


def rename_category(lg: Ledger, category_id: int, name: str) -> None:
    """Renames a category; recurring rules that file under it are rewritten to the new name."""
    c = _get_category(lg, category_id)
    if unicodedata.normalize("NFKC", name).strip() == c.name:
        return
    name = _category_name(lg, name, c.kind, skip=c.id)
    rules = []
    for r, word in _rules_using(lg, c):
        head, sep, note = r.line.partition("#")
        words = head.split()
        words[words.index(word)] = name
        r.line = " ".join(words) + (f" #{note}" if sep else "")
        rules.append(r)
    repo.rename_category(lg.db, category_id, name, rules)


def set_category_color(lg: Ledger, category_id: int, color: str | None) -> None:
    _get_category(lg, category_id)
    if color and color not in CATEGORY_COLORS:
        color = _hex_color(color)
        if color is None:
            raise FinanceError("沒有這個顏色，色碼格式像 #3A7BD5")
    repo.set_category_color(lg.db, category_id, color or None)


def set_category_archived(lg: Ledger, category_id: int, archived: bool) -> None:
    _get_category(lg, category_id)
    repo.set_category_archived(lg.db, category_id, archived)


def delete_category(lg: Ledger, category_id: int) -> None:
    """Only a category nothing uses: no entries, no subcategories, no recurring rule (else 封存 it)."""
    c = _get_category(lg, category_id)
    n = repo.category_use_counts(lg.db).get(c.id or 0, 0)
    if n:
        raise FinanceError(f"「{c.name}」有 {n} 筆紀錄，不能刪除，可以封存")
    if any(x.parent_id == c.id for x in repo.list_categories(lg.db, c.kind)):
        raise FinanceError(f"「{c.name}」底下還有子類別，要先把它們移出來")
    if _rules_using(lg, c):
        raise FinanceError(f"週期性收支還用到「{c.name}」，不能刪除，可以封存")
    repo.delete_category(lg.db, category_id)


def move_category(lg: Ledger, category_id: int, step: int) -> None:
    """Swaps a category with its neighbour among its siblings (the tops of its kind, or one top's subcategories);
    archived ones are listed last, so they move among themselves."""
    c = _get_category(lg, category_id)
    cats = repo.list_categories(lg.db, c.kind)  # by sort, id
    tops = {x.id for x in cats if x.parent_id is None}
    level = c.parent_id if c.parent_id in tops else None  # a stray subcategory sits with the tops, as in _tree
    sibs = [x for x in cats if (x.parent_id if x.parent_id in tops else None) == level and x.archived == c.archived]
    i = next(k for k, x in enumerate(sibs) if x.id == c.id)
    j = i + (1 if step > 0 else -1)
    if not 0 <= j < len(sibs):
        return
    sibs[i], sibs[j] = sibs[j], sibs[i]
    repo.set_category_sorts(lg.db, [(x.id or 0, k + 1) for k, x in enumerate(sibs)])


def set_category_parent(lg: Ledger, category_id: int, parent_id: int | None) -> None:
    """Files a category under another (子類別, one level only), or back at the top with None."""
    c = _get_category(lg, category_id)
    if parent_id is not None:
        p = repo.get_category(lg.db, parent_id)
        if p is None:
            raise FinanceError("找不到上層分類")
        if p.id == c.id:
            raise FinanceError("分類不能放在自己底下")
        if p.kind != c.kind:
            raise FinanceError("收入和支出分類不能互相放")
        if p.parent_id is not None:
            raise FinanceError(f"「{p.name}」已經是子類別，子類別底下不能再分")
        if any(x.parent_id == c.id for x in repo.list_categories(lg.db, c.kind)):
            raise FinanceError(f"「{c.name}」底下還有子類別，要先把它們移出來")
    repo.set_category_parent(lg.db, category_id, parent_id)


def set_total_budget(lg: Ledger, amount: str) -> None:
    d = _amount(amount, "總預算")
    repo.set_setting(lg.db, "budget_total", str(d) if d is not None else "")


def _amount(v: object, label: str) -> Decimal | None:
    # Full-width digits from the 注音 IME, thousands commas, 元/%, and a trailing 萬 (30萬 = 300,000).
    s = unicodedata.normalize("NFKC", str(v or "")).replace(",", "").replace(" ", "").rstrip("元%")
    if not s:
        return None
    scale = Decimal(1)
    if s.endswith("萬"):
        s, scale = s[:-1], Decimal(10000)
    try:
        d = Decimal(s) * scale
    except InvalidOperation:
        raise FinanceError(f"{label}要是數字") from None
    if not d.is_finite() or d < 0:
        raise FinanceError(f"{label}不能是負數")
    return d or None


# ── 規劃 ────────────────────────────────────────────────────────────────


def _averages(lg: Ledger) -> dict[str, Any]:
    """Monthly averages over the months that have data: net savings and income over the last 6,
    spending over the last 12."""
    flows = _flows(lg)
    this_month = lg.today().isoformat()[:7]
    months6 = [m for m in (shift_month(this_month, -i) for i in range(6)) if m in flows]
    months12 = [m for m in (shift_month(this_month, -i) for i in range(12)) if m in flows]
    income6 = [_sum(flows, m, "income") for m in months6]
    nets = [_sum(flows, m, "income") - _sum(flows, m, "expense") for m in months6]
    spend12 = sum((_sum(flows, m, "expense") for m in months12), ZERO)
    return {
        "net": sum(nets, ZERO) / len(nets) if nets else None,
        "income": sum(income6, ZERO) / len(income6) if income6 else None,
        "spend": spend12 / len(months12) if months12 else None,
        "months12": len(months12),
    }


def _recent_averages(lg: Ledger) -> tuple[Decimal, Decimal, int]:
    """(average monthly net savings over the last 6 months with data, annual spending, months used)."""
    a = _averages(lg)
    return a["net"] or ZERO, (a["spend"] or ZERO) * 12, a["months12"]


def _scope_saved(v: dict[str, Any], scope: str, ids: list[int]) -> Decimal:
    """What a goal has so far by its 追蹤範圍, for every scope but the shared "total"."""
    if scope == "accounts":
        return sum((v["acc_value_twd"].get(i, ZERO) for i in ids), ZERO)
    # cash / cash_deposit: TWD bank and cash balances plus the TWD cash in broker accounts (never the stocks).
    out = ZERO
    for a, bal, _ in v["accounts"]:
        if a.archived or a.currency != "TWD":
            continue
        if a.type in ("bank", "cash", "broker_tw", "broker_us"):
            out += bal
        elif a.type == "deposit" and scope == "cash_deposit":
            out += v["acc_value_twd"].get(a.id or 0, ZERO)
    return out


def plan(lg: Ledger) -> dict[str, Any]:
    v = lg._valuation()
    total: Decimal = v["total"]
    accounts = {a.id: a for a, _, _ in v["accounts"]}

    targets = _targets(lg)
    classes = {k: float(x) for k, x in v["classes"].items()}
    rebalance = [
        {
            "label": r.label,
            "value": fmt.money(Decimal(str(round(r.value)))),
            "current": r.current,
            "target": r.target,
            "target_raw": targets.get(r.label, 0),
            "trade": fmt.money(Decimal(str(round(r.trade))), signed=True),
            "trade_sign": 1 if r.trade > 0.5 else -1 if r.trade < -0.5 else 0,
            "off": round((r.current - r.target) * 100, 1),
        }
        for r in planner.rebalance(classes, targets)
    ]

    income = _averages(lg)["income"]
    # Plans counting the net worth share what the account plans have not claimed, earliest first,
    # so nothing is counted twice.
    rows = repo.list_life_plans(lg.db)
    claimed = {i for p in rows if p.scope == "accounts" for i in p.account_ids or [] if i in accounts}
    pool = [total - sum((v["acc_value_twd"].get(i, ZERO) for i in claimed), ZERO)]
    plans = [_life_plan(lg, p, v, pool, income) for p in rows]
    return {
        "rebalance": rebalance,
        "life_plans": [p for p, _ in plans],
        "fire": _fire(lg, total, [(p["name"], e) for p, e in plans if e is not None]),
    }


# ── 人生計劃 ──────────────────────────────────────────────────────────────


def _loan(p: LifePlan) -> tuple[float, planner.Loan | None]:
    """(down payment, loan) in today's money. No down ratio = paid in full; a loan needs rate and term."""
    price = float(p.price)
    if p.down_ratio is None:
        return price, None
    down = price * float(p.down_ratio) / 100
    principal = price - down
    if principal <= 0 or p.loan_rate is None or not p.loan_years:
        return down, None
    return down, planner.amortize(principal, float(p.loan_rate) / 100, float(p.loan_years), float(p.grace_years or 0))


def _plan_month(lg: Ledger, p: LifePlan) -> int | None:
    """Months from today to the plan's month (at least 1), or None without a month.

    A month already past comes out as 0 or less: the purchase is done, so the projection takes no lump
    for it any more, only the loan payments and running costs from where they are now (2026-10-23: it
    used to land on next month and take the down payment a second time).
    """
    if not p.target_month:
        return None
    today = lg.today()
    ahead = _months_ahead(today, p.target_month)
    if ahead < 0:
        return ahead + 1
    return max(1, planner.months_between(today, Date.fromisoformat(p.target_month + "-01")) + 1)


def _months_ahead(today: Date, month: str) -> int:
    """Calendar months from this month to `month` (YYYY-MM): next month is 1, last month −1."""
    return int(month[:4]) * 12 + int(month[5:7]) - (today.year * 12 + today.month)


def _life_plan(
    lg: Ledger, p: LifePlan, v: dict[str, Any], pool: list[Decimal], income: Decimal | None
) -> tuple[dict[str, Any], planner.PlanEvent | None]:
    """The row for the 人生計劃 card, and its event for the projection (active plans with a month).

    pool: [net worth not yet set aside for an earlier plan]; plans without accounts draw from it.
    """
    down, loan = _loan(p)
    need = down + float(p.one_off or 0)
    ids = [i for i in p.account_ids or [] if i in v["acc_by_id"]] if p.scope == "accounts" else []
    if p.scope != "total":
        saved = float(_scope_saved(v, p.scope, ids))
    else:
        saved = max(0.0, min(float(pool[0]), need))
        pool[0] -= Decimal(str(saved))
    left = need - saved
    # Months left to save, in calendar months (in October: November is 1, December 2), at least 1 while
    # the target month has not passed (this month: the whole rest now); 0 once it has, which shows 已過期限.
    months = None
    overdue = False
    if p.target_month:
        ahead = _months_ahead(lg.today(), p.target_month)
        overdue = ahead < 0
        months = 0 if overdue else max(1, ahead)
    extra = float(p.monthly_cost or 0) - float(p.rent_saved or 0)
    top_payment = max(loan.grace_payment, loan.payment) if loan else None
    burden = top_payment / float(income) if top_payment and income and income > 0 else None
    t = _advice_thresholds(lg)
    level = None
    if burden is not None:
        level = "warn" if burden * 100 > t["loan_warn_pct"] else "note" if burden * 100 > t["loan_note_pct"] else "ok"

    def money(x: float | None, signed: bool = False) -> str | None:
        return None if x is None else fmt.money(Decimal(round(x)), signed=signed)

    def raw(d: Decimal | None) -> str:
        return "" if d is None else f"{d.normalize():f}"

    row = {
        "id": p.id,
        "kind": p.kind,
        "kind_label": LIFE_PLAN_KINDS.get(p.kind, p.kind),
        "name": p.name,
        "target_month": p.target_month,
        "active": p.active,
        "price": money(float(p.price)),
        "need": money(need),
        "down": money(down),
        "one_off": money(float(p.one_off)) if p.one_off else None,
        "saved": money(min(saved, need)),
        "ratio": min(1.0, saved / need) if need > 0 else 1.0,
        "left": money(left) if left > 0 else None,
        "months_left": months,
        "per_month": money(left / months) if left > 0 and months else None,
        "overdue": left > 0 and overdue,
        "loan": None
        if loan is None
        else {
            "principal": money(float(p.price) - down),
            "payment": money(loan.payment),
            "grace_payment": money(loan.grace_payment) if loan.grace_months else None,
            "grace_months": loan.grace_months,
            "years": raw(p.loan_years),
            "total_interest": money(loan.total_interest),
        },
        "extra_monthly": money(extra, signed=True) if extra else None,
        "burden": burden,
        "burden_level": level,
        "scope": p.scope,
        "scope_label": PLAN_SCOPES.get(p.scope, p.scope),
        "account_ids": ids,
        "accounts": [v["acc_by_id"][i].name for i in ids],
        "input": {
            "id": p.id, "kind": p.kind, "name": p.name, "target_month": p.target_month or "",
            "price": raw(p.price), "down_ratio": raw(p.down_ratio), "one_off": raw(p.one_off),
            "loan_rate": raw(p.loan_rate), "loan_years": raw(p.loan_years), "grace_years": raw(p.grace_years),
            "monthly_cost": raw(p.monthly_cost), "rent_saved": raw(p.rent_saved), "account_ids": ids,
            "scope": p.scope, "active": p.active,
        },
    }  # fmt: skip
    month = _plan_month(lg, p)
    event = planner.PlanEvent(month, need, loan, extra) if p.active and month is not None else None
    return row, event


def save_life_plan(lg: Ledger, data: dict[str, Any]) -> int:
    # The user names the plan; the kind is no longer chosen (2026-10-13), new plans are "other".
    kind = str(data.get("kind") or "other")
    if kind not in LIFE_PLAN_KINDS:
        raise FinanceError("請選擇計劃類型")
    name = str(data.get("name", "")).strip()
    if not name:
        raise FinanceError("要有名稱")
    price = _amount(data.get("price"), "目標金額")
    if not price:
        raise FinanceError("目標金額要大於 0")
    month = str(data.get("target_month") or "").strip() or None
    if month:
        try:
            month = Date.fromisoformat(month[:7] + "-01").isoformat()[:7]
        except ValueError:
            raise FinanceError("目標年月要是 YYYY-MM 格式") from None
    down = _amount(data.get("down_ratio"), "頭期款比例")
    if down is None and str(data.get("down_ratio") or "").strip():
        down = ZERO  # "0" means a full loan, not "paid in full"
    if down is not None and down > 100:
        raise FinanceError("頭期款比例不能超過 100%")
    years = _amount(data.get("loan_years"), "貸款年期")
    grace = _amount(data.get("grace_years"), "寬限期")
    if grace and years and grace >= years:
        raise FinanceError("寬限期要比貸款年期短")
    rate = _amount(data.get("loan_rate"), "貸款利率")
    if rate is None and str(data.get("loan_rate") or "").strip():
        rate = ZERO
    ids = list(data.get("account_ids") or [])
    # Callers that send no scope (older ones) meant: ticked accounts, else the shared net worth.
    scope = str(data.get("scope") or ("accounts" if ids else "total"))
    if scope not in PLAN_SCOPES:
        raise FinanceError("請選擇追蹤範圍")
    if scope == "accounts" and not ids:
        raise FinanceError("自訂帳戶要勾選至少一個帳戶")
    try:
        pid = int(data["id"]) if data.get("id") is not None else None
        ids = [int(i) for i in ids]
    except (TypeError, ValueError):
        raise FinanceError("找不到這個計劃") from None
    plan = LifePlan(
        pid, kind, name, price, month, down,
        _amount(data.get("one_off"), "一次性費用"), rate, years, grace,
        _amount(data.get("monthly_cost"), "每月持有成本"), _amount(data.get("rent_saved"), "省下的房租"),
        ids if scope == "accounts" else [], bool(data.get("active", True)), scope=scope,
    )  # fmt: skip
    return repo.save_life_plan(lg.db, plan)


def delete_life_plan(lg: Ledger, plan_id: int) -> None:
    repo.delete_life_plan(lg.db, plan_id)


# ── 健檢 ──────────────────────────────────────────────────────────────────


def _advice_thresholds(lg: Ledger) -> dict[str, float]:
    try:
        saved = json.loads(repo.get_setting(lg.db, "advice", "{}"))
    except ValueError:
        saved = {}
    out = dict(advisor.DEFAULT_THRESHOLDS)
    for k in out:
        try:
            if saved.get(k) not in (None, ""):
                out[k] = float(saved[k])
        except (TypeError, ValueError, AttributeError):
            pass
    return out


def save_advice_thresholds(lg: Ledger, values: dict[str, Any]) -> None:
    out = {}
    for k in advisor.DEFAULT_THRESHOLDS:
        s = str(values.get(k, "") or "").strip()
        if not s:
            continue
        try:
            x = float(s)
        except ValueError:
            raise FinanceError("健檢門檻要是數字") from None
        if x < 0:
            raise FinanceError("健檢門檻不能是負數")
        out[k] = x
    repo.set_setting(lg.db, "advice", json.dumps(out))


def advice(lg: Ledger) -> dict[str, Any]:
    v = lg._valuation()
    t = _advice_thresholds(lg)
    avg = _averages(lg)
    liquid = deposits = ZERO
    for a, bal, _ in v["accounts"]:
        if a.archived:
            continue
        if a.type in ("bank", "cash") and a.currency == "TWD":
            liquid += bal
        elif a.type == "deposit":
            deposits += v["acc_value_twd"].get(a.id or 0, ZERO)

    total: Decimal = v["total"]
    holdings = [
        advisor.Holding(h["name"], float(h["value_twd"]), h["kind"] in ("etf", "bond_etf"), MARKET_LABELS.get(h["market"], "海外股"))
        for h in v["open"]
    ]
    foreign = sum((h["value_twd"] for h in v["open"] if h["currency"] != "TWD"), ZERO)
    for a, bal, _ in v["accounts"]:
        if not a.archived and a.currency != "TWD" and bal > 0:
            foreign += bal * (v["rate"](a.currency) or ZERO)
    brokers: dict[str, Decimal] = {}
    for acc_id, value in v["acc_hold_twd"].items():
        acc = v["acc_by_id"][acc_id]
        name = acc.group_name or acc.name  # a multi-currency account is one broker
        brokers[name] = brokers.get(name, ZERO) + value
    drift = []
    if holdings:
        classes = {k: float(x) for k, x in v["classes"].items()}
        drift = [(r.label, r.current, r.target, r.trade) for r in planner.rebalance(classes, _targets(lg))]

    needs, loans, loan_names = [], [], []
    horizon = round(t["near_years"] * 12)
    for p in repo.list_life_plans(lg.db):
        if not p.active:
            continue
        down, loan = _loan(p)
        month = _plan_month(lg, p)
        if month is not None and 0 < month <= horizon:  # a past purchase needs no cash on hand
            needs.append(advisor.Need(p.name, p.target_month or "", down + float(p.one_off or 0)))
        if loan:
            loans.append(max(loan.grace_payment, loan.payment))
            loan_names.append(p.name)
    for name, pay in lg.loan_payments():  # loans already running
        loans.append(float(pay))
        loan_names.append(name)

    inputs = advisor.Inputs(
        liquid=float(liquid),
        cash_and_deposits=float(liquid + deposits),
        monthly_spend=float(avg["spend"]) if avg["spend"] else None,
        monthly_income=float(avg["income"]) if avg["income"] else None,
        monthly_net=float(avg["net"]) if avg["net"] is not None else None,
        drift=drift,
        holdings=holdings,
        needs=needs,
        loan_payment=sum(loans) if loans else None,
        loan_plans=loan_names,
        deposits=[advisor.Deposit(d["name"], d["days_left"]) for d in lg._deposits(v) if d["days_left"] is not None],
        total=float(total),
        foreign=float(foreign),
        brokers=[(k, float(x)) for k, x in brokers.items()],
    )
    items = advisor.check(inputs, t) if total > 0 else []
    return {"items": items, "thresholds": {k: f"{x:g}" for k, x in t.items()}}


MARKET_LABELS = {"TWSE": "台股", "TPEX": "台股", "US": "美股", "HK": "港股"}


# ── 股利 ──────────────────────────────────────────────────────────────────

UPCOMING_DAYS = 60


def dividend_report(lg: Ledger) -> dict[str, Any]:
    """The 股利 card: last 12 months, yield on cost, share of spending, coming 除息 (DESIGN.md v1.4)."""
    v = lg._valuation()
    today = lg.today()
    paid = lg._paid_dividends(v)
    avg = _averages(lg)
    annual = avg["spend"] * 12 if avg["spend"] else None
    s = dividends.summarize(paid, {h["symbol"]: h["cost_twd"] for h in v["open"]}, annual, today)
    names = {h["symbol"]: h["name"] for h in v["holdings"].values()}

    held = {h["symbol"]: h for h in v["open"]}
    end = Date.fromordinal(today.toordinal() + UPCOMING_DAYS).isoformat()
    upcoming = []
    for sym, ex, cash, pay in repo.dividend_events(lg.db, held, today.isoformat(), end):
        h = held[sym]
        upcoming.append({
            "symbol": sym, "name": h["name"], "ex_date": ex, "pay_date": pay,
            "cash": fmt.price(cash) if cash is not None else None, "currency": h["currency"],
            "estimate": fmt.money(cash * h["qty"], h["currency"]) if cash is not None else None,
        })  # fmt: skip

    return {
        "has": bool(paid) or bool(upcoming),
        "ttm": fmt.money(s.ttm),
        "ytd": fmt.money(s.ytd),
        "yield_on_cost": fmt.pct(s.yield_on_cost, Decimal(1)) if s.yield_on_cost is not None else None,
        "cover": fmt.pct(s.cover, Decimal(1)) if s.cover is not None else None,
        "by_symbol": [
            {"symbol": k, "name": names.get(k, k), "amount": fmt.money(x), "ratio": float(x / s.ttm) if s.ttm else 0.0,
             "held": k in held}
            for k, x in s.by_symbol
        ],
        "upcoming": upcoming,
    }


def _targets(lg: Ledger) -> dict[str, float]:
    try:
        raw = json.loads(repo.get_setting(lg.db, "targets", ""))
        return {k: float(raw.get(k, 0)) for k in DEFAULT_TARGETS}
    except (ValueError, AttributeError):
        return {k: float(x) for k, x in DEFAULT_TARGETS.items()}


def save_targets(lg: Ledger, values: dict[str, Any]) -> None:
    out = {}
    for k in DEFAULT_TARGETS:
        try:
            x = float(str(values.get(k, 0) or 0))
        except ValueError:
            raise FinanceError(f"{k}的比例要是數字") from None
        if x < 0:
            raise FinanceError(f"{k}的比例不能是負數")
        out[k] = x
    if sum(out.values()) <= 0:
        raise FinanceError("目標比例加起來要大於 0")
    repo.set_setting(lg.db, "targets", json.dumps(out))


def _plan_params(lg: Ledger) -> dict[str, str]:
    try:
        saved = json.loads(repo.get_setting(lg.db, "plan", "{}"))
    except ValueError:
        saved = {}
    return {k: str(saved.get(k, d)) for k, d in DEFAULT_PLAN.items()}


def save_plan(lg: Ledger, values: dict[str, Any]) -> None:
    params = _plan_params(lg)
    for k in DEFAULT_PLAN:
        if k in values:
            s = str(values[k] or "").replace(",", "").strip()
            if s:
                try:
                    float(s)
                except ValueError:
                    raise FinanceError("試算的欄位要是數字") from None
            params[k] = s
    repo.set_setting(lg.db, "plan", json.dumps(params))


def _fire(lg: Ledger, total: Decimal, events: list[tuple[str, planner.PlanEvent]] | None = None) -> dict[str, Any]:
    params = _plan_params(lg)
    monthly_auto, spend_auto, months_of_data = _recent_averages(lg)
    auto = {"current": float(total), "monthly": float(monthly_auto), "spend": float(spend_auto)}

    def val(k: str, default: float) -> float:
        return float(params[k]) if params[k] != "" else default

    current = val("current", auto["current"])
    monthly = val("monthly", auto["monthly"])
    spend = val("spend", auto["spend"])
    ret, infl, wd = val("return", 6), val("inflation", 2), val("withdrawal", 4)
    if spend <= 0:
        return {"params": params, "auto": _auto_strings(auto), "months_of_data": months_of_data, "ready": False}
    r = planner.fire(current, monthly, ret / 100, infl / 100, spend, wd / 100)
    reach = r.months_to_target
    today = lg.today()

    def year_of(months: int | None) -> int | None:
        return None if months is None else today.year + (months + today.month - 1) // 12

    with_plans = None
    if events:
        p = planner.fire(current, monthly, ret / 100, infl / 100, spend, wd / 100, events=[e for _, e in events])
        delay = None if p.months_to_target is None or reach is None else round((p.months_to_target - reach) / 12, 1)
        with_plans = {
            "names": [n for n, _ in events],
            "target": fmt.money(Decimal(str(round(p.target)))),
            "target_raw": p.target,
            "years": None if p.months_to_target is None else round(p.months_to_target / 12, 1),
            "year": year_of(p.months_to_target),
            "delay_years": delay,
            "series": [{"year": y, "value": round(x)} for y, x in p.series],
            "marks": [{"name": n, "year": e.month / 12} for n, e in events if e.month > 0],
        }
    return {
        "params": params,
        "auto": _auto_strings(auto),
        "months_of_data": months_of_data,
        "ready": True,
        "target": fmt.money(Decimal(str(round(r.target)))),
        "target_raw": r.target,
        "reached_now": reach == 0,
        "years": None if reach is None else round(reach / 12, 1),
        "year": year_of(reach),
        "series": [{"year": y, "value": round(x)} for y, x in r.series],
        "progress": min(1.0, current / r.target) if r.target else 0.0,
        "with_plans": with_plans,
    }


def _auto_strings(auto: dict[str, float]) -> dict[str, str]:
    return {k: str(round(x)) for k, x in auto.items()}
