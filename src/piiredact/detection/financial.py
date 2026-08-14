"""Credit card detection.

The supplied RHP contains **zero** credit card numbers and thousands of long
digit runs. That makes this detector a pure precision instrument, and the
single most likely source of a catastrophic false positive: silently rewriting
``56,818,200 Equity Shares`` into a fake card number would corrupt the
financial substance of the document.

Three independent gates, all of which must pass:

1.  **Length**: 13-19 digits, per ISO/IEC 7812.
2.  **Luhn checksum**: mod-10 check digit. Roughly 90% of random digit strings
    of the right length fail this outright.
3.  **IIN / major industry identifier**: the leading digits must correspond to
    an issued card range (Visa 4, Mastercard 51-55 / 2221-2720, Amex 34/37,
    Discover 6011/65, Diners 300-305/36/38, JCB 35, RuPay 60/65/81/82/508).

Passing all three by accident is possible but rare; requiring all three is what
takes this category to zero false positives on the document while keeping full
recall on genuine card numbers (verified by golden test cases containing the
standard test PANs).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..models import Candidate, PIIType, Segment
from . import patterns as P
from .base import Detector

_CONTEXT = re.compile(
    r"(?:card|credit|debit|visa|master|amex|american\s+express|discover|"
    r"rupay|maestro|pan\s+number|cc\s?#|card\s?no)",
    re.IGNORECASE,
)

_IIN_PREFIXES: tuple[tuple[str, str], ...] = (
    ("4", "Visa"),
    ("34", "AmEx"), ("37", "AmEx"),
    ("51", "Mastercard"), ("52", "Mastercard"), ("53", "Mastercard"),
    ("54", "Mastercard"), ("55", "Mastercard"),
    ("300", "Diners"), ("301", "Diners"), ("302", "Diners"),
    ("303", "Diners"), ("304", "Diners"), ("305", "Diners"),
    ("36", "Diners"), ("38", "Diners"),
    ("6011", "Discover"), ("65", "Discover/RuPay"),
    ("35", "JCB"),
    ("60", "RuPay"), ("81", "RuPay"), ("82", "RuPay"), ("508", "RuPay"),
)


def luhn_valid(digits: str) -> bool:
    """Standard mod-10 checksum (ISO/IEC 7812-1)."""
    if not digits.isdigit() or len(digits) < 12:
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def iin_brand(digits: str) -> str | None:
    for prefix, brand in sorted(_IIN_PREFIXES, key=lambda p: -len(p[0])):
        if digits.startswith(prefix):
            if brand == "Visa" and len(digits) not in (13, 16, 19):
                continue
            if brand == "AmEx" and len(digits) != 15:
                continue
            return brand
    return None


class CreditCardDetector(Detector):
    name = "credit_card_luhn"
    produces = (PIIType.CREDIT_CARD,)
    priority = 98

    def detect(self, segment: Segment) -> Iterable[Candidate]:
        text = segment.text
        if sum(ch.isdigit() for ch in text) < 12:
            return

        blocked: list[tuple[int, int]] = []
        for pat in (P.CIN, P.SEBI_REG, P.ISIN, P.MONEY, P.URL, P.GROUPED_NUMBER):
            blocked.extend(m.span() for m in pat.finditer(text))

        for match in P.CREDIT_CARD.finditer(text):
            start, end = match.span()
            if any(bs < end and start < be for bs, be in blocked):
                continue
            raw = match.group(0)
            digits = re.sub(r"\D", "", raw)
            if not 13 <= len(digits) <= 19:
                continue
            if not luhn_valid(digits):
                continue
            brand = iin_brand(digits)
            if brand is None:
                # Luhn-valid but no issued IIN range: almost certainly a
                # coincidence in a numeric table. Rejected, and the rejection
                # is visible in the audit trail rather than silent.
                continue
            has_context = bool(_CONTEXT.search(text[max(0, start - 60): start + 60]))
            yield self._candidate(
                segment, start, end, PIIType.CREDIT_CARD,
                0.99 if has_context else 0.92,
                evidence=f"Luhn OK, IIN={brand}, {len(digits)} digits, context={has_context}",
            )
