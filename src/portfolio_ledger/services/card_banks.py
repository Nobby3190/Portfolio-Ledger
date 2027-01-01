"""The banks whose card mail is read. Everything that differs between them is here and in the parser named here;
how to add one: DESIGN.md「新增一家銀行」."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from . import card_mail_cathay
from .card_mail import Charge


@dataclass(frozen=True)
class Bank:
    code: str  # stored in the database: never changes
    name: str  # shown
    domain: str  # the sender's, subdomains included
    notice: tuple[str, ...]  # the subject of a card notice has all of these
    parse: Callable[[bytes], list[Charge]]  # a whole notice → its charges, or card_mail.Unreadable
    version: int = 1  # raise it when parse reads more than before: mail already handled is then read again
    bill: tuple[str, ...] = ()  # the same for the monthly bill; only 檢查 Apple Mail counts them


CATHAY = Bank("cathay", "國泰世華", "cathaybk.com.tw", ("消費彙整通知",), card_mail_cathay.parse, bill=("信用卡", "電子帳單"))
BANKS = (CATHAY,)


def bank_name(code: str) -> str:
    return next((b.name for b in BANKS if b.code == code), code)
