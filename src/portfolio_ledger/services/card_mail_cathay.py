"""國泰世華 消費彙整通知 → charges.

Only the column names and the order of the cells are relied on, not classes, styles or how the tables are nested.
Each charge is two rows under two headers; the card number stands above its charges. Whatever else looks like a charge
or a card number makes the mail unreadable, so none is ever left out or put on another card without a word."""

from __future__ import annotations

import re

from .card_mail import Charge, Line, Unreadable, html_body, html_lines, like_a_charge, read_amount, read_day, read_time

HEAD1 = ("卡別", "行動卡號後4碼", "授權日期", "授權時間", "消費地區")
HEAD2 = ("消費金額", "商店名稱", "消費類別", "備註")
LABELS = {*HEAD1, *HEAD2} - {"卡別", "備註", "消費類別"}  # a cell with just one of these, outside a header: a new format
_MASK = r"[0-9*Xx -]*[*Xx][ -]*"  # 1234-56XX-XXXX-
CARD = re.compile(rf"(?<!行動)卡號(?:後4碼\s*:?\s*(?:{_MASK})?|\s*:?\s*{_MASK})([0-9]{{4}})(?!-?[0-9]|\s*[年元號])")
DIGITS = re.compile(r"(?<![0-9/$.,-])[0-9]{4}(?![0-9/-]|\s*[年元號])")  # not part of a date, phone number, price or address
MASKED = re.compile(r"(?<![*Xx])[*Xx]{2,}[ -]*[0-9]{4}|[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{4}")
CARD_WORDS = re.compile(r"[末後]\s*[四4]\s*[碼位]|卡號|尾號")

TITLE = re.compile(r"(?:卡號|[末後]\s*[四4]\s*[碼位]|尾號)\s*(?::|$|[0-9*Xx])")  # of a card, not words about card numbers
NAMED = re.compile(r"[^。:]{1,15}卡")  # 世界卡


def parse(raw: bytes) -> list[Charge]:
    charges: list[Charge] = []
    last4 = None
    other_card = False  # since last4 was read, something that may be the title of another card
    used = False  # last4 has a charge already
    rest = iter(html_lines(html_body(raw)))
    for line in rest:
        names = _names(line)
        if names == HEAD1:
            if last4 is None:
                raise Unreadable("no card number")
            if other_card:
                raise Unreadable("unexpected card number")
            _, _, day, at, region = _values(line, next(rest, []))
            second = next(rest, [])
            if _names(second) != HEAD2:
                raise Unreadable("unexpected columns")
            amount_text, merchant, category, note = _values(second, next(rest, []))
            currency, amount = read_amount(amount_text)
            if not re.fullmatch(r"[A-Z]{2,3}", region):
                raise Unreadable("unexpected region")
            used = True
            charges.append(Charge(last4, read_day(day), amount, currency, read_time(at), region, merchant, category, note))
        elif LABELS & set(names) or like_a_charge(line):
            raise Unreadable("unexpected columns")
        else:
            text = " ".join(c for c in line if c)
            found = set(CARD.findall(text))
            left = CARD.sub("", text)
            if len(found) > 1 or (not found and text.startswith("卡號後4碼")) or ("。" not in text and TITLE.search(left)):
                raise Unreadable("unexpected card number")  # or the next charges would go to the card before
            if found:
                (last4,) = found
                other_card = used = False
            other_card |= _may_be_a_card(left) or (used and bool(NAMED.fullmatch(text)))
    if not charges:
        raise Unreadable("no charges")
    return charges


def _may_be_a_card(text: str) -> bool:
    if MASKED.search(text):
        return True
    return bool(DIGITS.search(text)) and (bool(CARD_WORDS.search(text)) or "。" not in text)


def _names(line: Line) -> tuple[str, ...]:
    return tuple(re.sub(r"[\s:]", "", c) for c in line if c)


def _values(head: Line, line: Line) -> Line:
    """The cells under the header's names, blank ones included."""
    if len(line) != len(head) or any(v and not h for h, v in zip(head, line)):
        raise Unreadable("columns do not match")
    return [v for h, v in zip(head, line) if h]
