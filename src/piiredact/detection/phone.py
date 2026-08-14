"""Phone number detection.

This is the category where a regex-only approach visibly fails on a financial
document. The RHP is dense with digit runs that a permissive phone regex will
match: share counts (``26,704,570``), rupee figures, CIN fragments, PIN codes,
dates and page references. Every one of those would be a false positive that
also *corrupts a financial figure* in the output document.

Strategy: regex proposes, ``phonenumbers`` disposes.

1.  A broad pattern proposes candidates cheaply.
2.  Google's ``libphonenumber`` (via the ``phonenumbers`` package) is asked
    whether the candidate is a valid number in the configured region. This is
    real telephony metadata - it knows Indian numbering plan rules that no
    hand-written regex encodes.
3.  Confidence is then adjusted by *context*: a number preceded by
    ``Telephone:`` or ``Mobile:`` is almost certainly a phone; a bare digit run
    with no label is treated with suspicion and needs library validation plus a
    plausible length.

All five formatting families present in the supplied document are covered and
pinned by unit tests: ``+ 91 20 4505 3237``, ``+91 22 40094400``,
``022-68052182``, ``+91-20-26234000``, ``+ 91 91586 40360``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..logging_setup import get_logger
from ..models import Candidate, PIIType, Segment
from . import patterns as P
from .base import Detector

log = get_logger("detect.phone")

_LABEL = re.compile(
    r"(?:tele\s?phone|phone|tel|mobile|mob|fax|contact\s+no|helpline|"
    r"landline|cell)\s*(?:no\.?|number)?\s*[:\-]?\s*$",
    re.IGNORECASE,
)
#: Contexts that mean "this digit run is money or a share count, not a phone".
_FINANCIAL_LEFT = re.compile(r"(?:₹|Rs\.?|INR|USD|\$)\s*$", re.IGNORECASE)
_FINANCIAL_RIGHT = re.compile(
    r"^\s*(?:million|billion|crore|lakh|shares|equity|%)", re.IGNORECASE
)


class PhoneDetector(Detector):
    name = "phone_libphonenumber"
    produces = (PIIType.PHONE,)
    priority = 90

    def __init__(self, settings) -> None:
        super().__init__(settings)
        try:
            import phonenumbers

            self._pn = phonenumbers
        except ImportError:  # graceful degradation, loudly recorded
            self._pn = None
            log.warning(
                "phonenumbers_unavailable",
                extra={"impact": "falling back to regex+heuristics; precision will drop"},
            )

    def detect(self, segment: Segment) -> Iterable[Candidate]:
        text = segment.text
        if not any(ch.isdigit() for ch in text):
            return

        # Suppress candidates that fall inside a known non-PII identifier.
        blocked: list[tuple[int, int]] = []
        for pat in (P.CIN, P.SEBI_REG, P.ISIN, P.MONEY, P.GROUPED_NUMBER, P.URL):
            blocked.extend(m.span() for m in pat.finditer(text))

        for match in P.PHONE.finditer(text):
            start, end = match.span()
            raw = match.group(0).strip()
            if any(bs < end and start < be for bs, be in blocked):
                continue

            digits = re.sub(r"\D", "", raw)
            if not 8 <= len(digits) <= 15:
                continue

            left = text[max(0, start - 24): start]
            right = text[end: end + 16]
            if _FINANCIAL_LEFT.search(left) or _FINANCIAL_RIGHT.match(right):
                continue

            labelled = bool(_LABEL.search(left))
            valid, reason = self._validate(raw)

            if valid:
                confidence = 0.97 if labelled else 0.90
            elif labelled and 10 <= len(digits) <= 13:
                # Library said no, but the document explicitly labels it a
                # telephone. Trust the document; a missed phone number is a
                # privacy breach, a false positive here is a labelled field.
                confidence = 0.82
                reason = "library-invalid but explicitly labelled"
            elif len(digits) >= 10 and raw.lstrip().startswith("+"):
                confidence = 0.72
                reason = "international prefix, plausible length"
            else:
                continue

            # Trim leading/trailing whitespace absorbed by the pattern.
            lead = len(raw) - len(raw.lstrip())
            trail = len(raw) - len(raw.rstrip())
            yield self._candidate(
                segment, start + lead, end - trail, PIIType.PHONE, confidence,
                evidence=f"{reason}; {len(digits)} digits; labelled={labelled}",
            )

    def _validate(self, raw: str) -> tuple[bool, str]:
        if self._pn is None:
            return False, "no library"
        for region in ("IN", "US", None):
            try:
                parsed = self._pn.parse(raw, region)
            except Exception:
                continue
            try:
                if self._pn.is_valid_number(parsed):
                    kind = self._pn.number_type(parsed)
                    return True, f"libphonenumber valid ({region or 'intl'}, type={kind})"
            except Exception:
                continue
        return False, "libphonenumber rejected"
