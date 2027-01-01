"""What every bank's card mail has in common: the record a parser returns, and tools to read a mail with. Pure.

A bank's own parser (card_mail_cathay.py) never guesses: when a mail isn't exactly as expected it raises Unreadable,
whose text never quotes the mail. How to add a bank: DESIGN.md「新增一家銀行」."""

from __future__ import annotations

import email
import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal
from email import errors
from html.parser import HTMLParser

CURRENCIES = {
    "NT$": "TWD", "NT": "TWD", "NTD": "TWD", "新臺幣": "TWD", "新台幣": "TWD", "臺幣": "TWD", "台幣": "TWD",
    "US$": "USD", "US": "USD", "美元": "USD", "美金": "USD", "日圓": "JPY", "日元": "JPY", "日幣": "JPY", "€": "EUR", "歐元": "EUR",
    "HK$": "HKD", "港幣": "HKD", "港元": "HKD", "RMB": "CNY", "人民幣": "CNY", "£": "GBP", "英鎊": "GBP", "₩": "KRW", "韓元": "KRW", "韓幣": "KRW",
    "韓圜": "KRW", "澳幣": "AUD", "加幣": "CAD", "新加坡幣": "SGD", "泰銖": "THB", "$": "", "元": "", "": "",
}  # fmt: skip
NAMES = "|".join(sorted((re.escape(k) for k in CURRENCIES if k and not k.isascii() and k != "元"), key=len, reverse=True))
AMOUNT = re.compile(
    rf"(\()?(-)?\s*([A-Za-z]{{2,3}}\$?|\$|{NAMES})?\s*(-)?\s*([0-9]{{1,3}}(?:,[0-9]{{3}})+|[0-9]+)(\.[0-9]+)?\s*([A-Za-z]{{3}}|{NAMES}|元)?(?(1)\))"
)
REFUND = re.compile("退款|退貨|退刷|刷退|取消|沖[正銷回]")
INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")
CUT_SHORT = (
    errors.CloseBoundaryNotFoundDefect,
    errors.StartBoundaryNotFoundDefect,
    errors.InvalidBase64PaddingDefect,
    errors.InvalidBase64LengthDefect,
)
MAX_DEPTH = 100
HIDES = re.compile(r"display\s*:\s*none", re.IGNORECASE)
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}  # never closed
# In the small print an amount or date stands within a sentence; in a table it has the cell to itself, or after a label.
_UNIT = rf"(?:NT\$?|[A-Z]{{1,2}}\$|\$|¥|{NAMES}|(?:NTD|TWD|USD|JPY|EUR|HKD|CNY|RMB|GBP|KRW|AUD|CAD|SGD|THB|US)(?![A-Z]))"
_MONEY = rf"[(-]?\s*(?:{_UNIT}\s*-?\s*[0-9][0-9,.]*|[0-9][0-9,.]*\s*(?:元|{_UNIT}))"
_DAY = r"(?:(?:[0-9]{2,4}[/-])?[0-9]{1,2}[/-][0-9]{1,2}|[0-9]{2,4}\.[0-9]{1,2}\.[0-9]{1,2}|(?:民國 ?)?(?:[0-9]{2,4} ?年 ?)?[0-9]{1,2} ?月 ?[0-9]{1,2} ?日)"
_TIME = r"(?:[上下]午 ?|[AP]M ?)?[0-9]{1,2}(?::[0-9]{2}(?::[0-9]{2})?| ?時 ?[0-9]{1,2} ?分)(?: ?[AP]M)?"
AMOUNT_CELL = re.compile(rf"(?:^|:)\s*{_MONEY}\)?\s*元?\s*(?:[(*].*)?$", re.IGNORECASE)
AMOUNT_FIRST = re.compile(_MONEY, re.IGNORECASE)
DATE_CELL = re.compile(rf"{_DAY}(?: ?{_TIME})?", re.IGNORECASE)
DATE_THEN_AMOUNT = re.compile(rf"{_DAY}(?![0-9]).*{_UNIT}\s*[0-9]", re.IGNORECASE)
DATE_FIRST = re.compile(r"(?:[0-9]{2,4}([/.-])[0-9]{1,2}\1[0-9]{1,2}|[0-9]{1,2}/[0-9]{1,2}|(?:民國 ?)?(?:[0-9]{2,4} ?年 ?)?[0-9]{1,2} ?月 ?[0-9]{1,2} ?日)(?![0-9/-])")
NUMBER_CELL = re.compile(r"[(-]?\s*[1-9](?:[0-9]+|[0-9]{0,2}(?:,[0-9]{3})+|(?=\.))(?:\.[0-9]+)?\)?")  # not 0800 or the 1 of a note
AMOUNT_THEN_MORE = re.compile(rf"{_MONEY}\s+(?!以上|以下|起|或|至)[^\s(]", re.IGNORECASE)
LABEL_AMOUNT = re.compile(rf"(?:交易|刷卡|消費|簽帳)金額\s*{_MONEY}\s*元?", re.IGNORECASE)
TIME_CELL = re.compile(_TIME, re.IGNORECASE)
Line = list[str]  # the cells of one table row, or one piece of text outside any


class Unreadable(Exception):
    """Not in the expected format."""


@dataclass(frozen=True)
class Charge:
    """One charge in a mail. "" = this bank doesn't say, or left it out."""

    last4: str
    date: str  # YYYY-MM-DD, authorised on
    amount: Decimal  # negative: paid back
    currency: str
    time: str = ""
    region: str = ""  # TW, or the country
    merchant: str = ""
    category: str = ""  # the bank's own
    note: str = ""

    @property
    def refund(self) -> bool:
        return bool(REFUND.search(f"{self.category} {self.note}"))


def message_key(raw: bytes) -> str:
    """Tells one mail from another wherever it is filed: a hash of its Message-ID, else of all of it."""
    found = email.message_from_bytes(raw).get("Message-ID")
    return hashlib.sha256(str(found).strip().encode("utf-8", "replace") if found else raw).hexdigest()


def read_day(text: str) -> str:
    """2026/11/26, 2026年11月26日 or 115年11月26日 → 2026-11-26"""
    try:
        if m := re.fullmatch(r"([0-9]{4})([/.-])([0-9]{1,2})\2([0-9]{1,2})", text):
            y, month, d = m.group(1, 3, 4)
        else:  # a year of three digits is 民國
            y, month, d = re.fullmatch(r"(?:民國)?([0-9]{3,4})年([0-9]{1,2})月([0-9]{1,2})日", text.replace(" ", "")).groups()  # type: ignore[union-attr]
        return date(int(y) + (1911 if len(y) == 3 else 0), int(month), int(d)).isoformat()
    except (AttributeError, ValueError):
        raise Unreadable("unexpected date") from None


def read_time(text: str) -> str:
    try:
        parts = re.fullmatch(r"([0-9]{1,2}):([0-9]{2})(?::([0-9]{2}))?", text).groups("0")  # type: ignore[union-attr]
        at = time(*map(int, parts))
    except (AttributeError, ValueError):
        raise Unreadable("unexpected time") from None
    return at.isoformat() if at.second else at.isoformat("minutes")


def read_amount(text: str) -> tuple[str, Decimal]:
    """NT$1,234 or 新臺幣1,234元 → ("TWD", 1234); the currency is "" when there is none, or just a $ or 元."""
    m = AMOUNT.fullmatch(text.replace("\u2212", "-"))
    if not m:
        raise Unreadable("unexpected amount")
    paren, minus1, unit, minus2, whole, cents, after = m.groups()
    if unit and after and after != "元":
        raise Unreadable("unexpected amount")
    unit = (unit or after or "").upper()
    amount = Decimal(whole.replace(",", "") + (cents or ""))
    return CURRENCIES.get(unit, unit.rstrip("$")), -amount if paren or minus1 or minus2 else amount


def like_a_charge(line: Line) -> bool:
    """Whether a line a parser has no use for may be a charge all the same. Then the mail is Unreadable: leaving it out
    would lose the charge without a word."""
    cells = [c.replace("\u2212", "-") for c in line if c]
    if any(AMOUNT_CELL.search(c) or (DATE_THEN_AMOUNT.match(c) and "。" not in c) for c in cells):
        return True
    if any(LABEL_AMOUNT.fullmatch(c) or (AMOUNT_THEN_MORE.match(c) and "。" not in c) for c in cells):
        return True
    if len(cells) > 2 and any(AMOUNT_FIRST.match(c) or NUMBER_CELL.fullmatch(c) for c in cells):
        return True
    dated = any(DATE_CELL.fullmatch(c) or (DATE_FIRST.match(c) and "。" not in c) for c in cells)
    return dated and (len(cells) > 2 or any(TIME_CELL.fullmatch(c) or re.fullmatch(r"[0-9][0-9,.]*", c) for c in cells))


# ── mail → HTML → lines of cells ──


def html_body(raw: bytes) -> str:
    root = email.message_from_bytes(raw)
    parts = [p for p in root.walk() if p.get_content_type() == "text/html" and p.get_content_disposition() != "attachment"]
    if len(parts) != 1:
        raise Unreadable("not one HTML body")
    data = parts[0].get_payload(decode=True)
    if not isinstance(data, bytes) or any(isinstance(d, CUT_SHORT) for p in root.walk() for d in p.defects):
        raise Unreadable("cut short")
    charset = parts[0].get_content_charset() or "utf-8"
    try:
        # What mail calls big5 is Microsoft's. A damaged character stays visible as one (U+FFFD).
        return data.decode("cp950" if charset == "big5" else charset, "replace")
    except LookupError:
        raise Unreadable("unknown charset") from None


class _Cell:
    def __init__(self) -> None:
        self.parts: list[str | list[list[_Cell]]] = []  # text, and tables as rows of cells


class _Tables(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Cell()
        self.open: list[_Cell | list[list[_Cell]]] = [self.root]  # cells and tables, outermost first
        self.hidden: list[str] = []  # the tags open from a <style>, or something with display:none, inwards

    def _table(self) -> list[list[_Cell]] | None:
        """Back to the innermost open table; its last cell may have been left open."""
        if not any(isinstance(x, list) for x in self.open):
            return None
        while not isinstance(self.open[-1], list):
            self.open.pop()
        return self.open[-1]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        top = self.open[-1]
        if self.hidden or tag in ("style", "script", "title") or HIDES.search(dict(attrs).get("style") or ""):
            if tag not in VOID:
                self.hidden.append(tag)
            if len(self.hidden) > MAX_DEPTH:
                raise Unreadable("nested too deep")
        elif tag == "table":
            if len(self.open) > MAX_DEPTH:
                raise Unreadable("nested too deep")
            if isinstance(top, list):  # a table straight inside a table: takes the last cell's place
                top.append([cell := _Cell()])
                self.open.append(top := cell)
            table: list[list[_Cell]] = []
            top.parts.append(table)
            self.open.append(table)
        elif tag == "tr":
            if (rows := self._table()) is not None:
                rows.append([])
        elif tag in ("td", "th"):
            if (rows := self._table()) is not None:
                if not rows:
                    rows.append([])
                rows[-1].append(cell := _Cell())
                self.open.append(cell)
        elif isinstance(top, _Cell):
            self._text(" " if tag in ("br", "p", "div", "li") else "")

    def handle_endtag(self, tag: str) -> None:
        if self.hidden:
            if tag in self.hidden:
                while self.hidden.pop() != tag:
                    pass
            elif tag in ("table", "tr", "td", "th"):  # what is around it ends, so it wasn't closed: where does it end?
                raise Unreadable("hidden text not closed")
        elif tag == "table":
            if self._table() is not None:
                self.open.pop()
        elif tag == "tr":
            self._table()
        elif tag in ("td", "th") and len(self.open) > 1 and isinstance(self.open[-1], _Cell):
            self.open.pop()
        elif tag in ("p", "div", "li"):
            self._text(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self._text(data)

    def _text(self, data: str) -> None:
        top = self.open[-1]
        if data and isinstance(top, _Cell):  # text between rows is only white space
            top.parts.append(data)


def html_lines(html: str) -> list[Line]:
    """Every table row, blank cells included, and every text outside of one, top to bottom, hidden text left out. Tables inside
    tables are opened up, so how deep the real ones sit doesn't matter; lines with nothing in them are left out."""
    p = _Tables()
    p.feed(html)
    p.close()
    if p.hidden:  # everything after it was left out
        raise Unreadable("hidden text not closed")
    return [line for line in _flat(p.root) if any(line)]


def _flat(cell: _Cell) -> list[Line]:
    out: list[Line] = []
    text = ""
    for part in [*cell.parts, []]:
        if isinstance(part, str):
            text += part
            continue
        if said := clean(text):
            out.append([said])
        text = ""
        for row in part:
            inside = [_flat(c) for c in row]
            if all(sum(map(len, lines)) <= 1 for lines in inside):  # one value each, however deep it sits
                out.append([lines[0][0] if lines else "" for lines in inside])
            else:
                for lines in inside:
                    out.extend(lines)
    return out


def clean(text: str) -> str:
    return " ".join(INVISIBLE.sub("", unicodedata.normalize("NFKC", text)).split())
