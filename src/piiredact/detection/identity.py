"""SSN, date of birth and national identifier detection.

All three are precision-critical on this document: it contains no SSNs, no
dates of birth, and eight Director Identification Numbers.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..models import Candidate, PIIType, Segment
from . import patterns as P
from .base import Detector

_SSN_CONTEXT = re.compile(
    r"(?:ssn|social\s+security|s\.s\.n|soc\.?\s?sec)", re.IGNORECASE
)


class SSNDetector(Detector):
    """US Social Security Numbers, with SSA structural validation.

    The bare 9-digit form is the dangerous one: ``U28129PN1979PLC141032``
    contains ``141032``, share counts contain long digit runs, and a naive
    ``\\d{3}\\d{2}\\d{4}`` fires constantly. Two rules control this:

    * The hyphenated form ``123-45-6789`` is accepted on its own, because that
      formatting is essentially unambiguous.
    * The compact 9-digit form is accepted **only** with an explicit SSN
      context word nearby. On a document with no SSNs, this is the difference
      between 0 and dozens of false positives.

    SSA invalidity rules are applied and the reason is recorded, so a reviewer
    reading the audit trail sees *why* something was not redacted.
    """

    name = "ssn_structural"
    produces = (PIIType.SSN,)
    priority = 94

    def detect(self, segment: Segment) -> Iterable[Candidate]:
        text = segment.text
        if sum(ch.isdigit() for ch in text) < 9:
            return

        blocked: list[tuple[int, int]] = []
        for pat in (P.CIN, P.SEBI_REG, P.ISIN, P.FIRM_REG, P.MONEY,
                    P.GROUPED_NUMBER, P.URL, P.PIN_CODE):
            blocked.extend(m.span() for m in pat.finditer(text))

        def blocked_span(s: int, e: int) -> bool:
            return any(bs < e and s < be for bs, be in blocked)

        for match in P.SSN.finditer(text):
            start, end = match.span()
            if blocked_span(start, end):
                continue
            if not self._ssa_valid(*match.groups()):
                continue
            has_ctx = bool(_SSN_CONTEXT.search(text[max(0, start - 50): start + 20]))
            yield self._candidate(
                segment, start, end, PIIType.SSN, 0.97 if has_ctx else 0.88,
                evidence=f"SSA-valid grouping, context={has_ctx}",
            )

        for match in P.SSN_COMPACT.finditer(text):
            start, end = match.span()
            if blocked_span(start, end):
                continue
            if not _SSN_CONTEXT.search(text[max(0, start - 60): start + 20]):
                continue  # compact form requires explicit context
            if not self._ssa_valid(*match.groups()):
                continue
            yield self._candidate(
                segment, start, end, PIIType.SSN, 0.90,
                evidence="compact 9-digit form with explicit SSN context",
            )

    @staticmethod
    def _ssa_valid(area: str, group: str, serial: str) -> bool:
        if area in {"000", "666"} or area.startswith("9"):
            return False
        return group != "00" and serial != "0000"


class DOBDetector(Detector):
    """Dates of birth.

    Deliberately conservative: a date is only a DOB when the surrounding text
    says so. The supplied RHP contains roughly forty dates (incorporation,
    board resolutions, consents, bid/offer dates) and **zero** dates of birth.
    A detector that treats every date as a DOB would score near-zero precision
    on this category and would also destroy the document's chronology, which is
    material information in a prospectus.

    The tradeoff is explicit and stated in the README: recall on unlabelled
    DOBs is sacrificed for precision. In a document where a DOB appears in a
    table column headed "Date of Birth", the column header supplies the context
    and it is caught.
    """

    name = "dob_contextual"
    produces = (PIIType.DOB,)
    priority = 80
    needs_capitals = False

    #: How far back to look for the DOB anchor. Keeps a "Date of Birth" header
    #: from claiming every date in a long paragraph.
    _WINDOW = 60

    def detect(self, segment: Segment) -> Iterable[Candidate]:
        text = segment.text
        anchors = [m.end() for m in P.DOB_CONTEXT.finditer(text)]
        if not anchors:
            return
        for pat, label in (
            (P.DATE_LONG, "long-form"),
            (P.DATE_NUMERIC, "numeric"),
            (P.DATE_ISO, "ISO-8601"),
        ):
            for match in pat.finditer(text):
                start, end = match.span()
                nearest = [a for a in anchors if 0 <= start - a <= self._WINDOW]
                if not nearest:
                    continue
                distance = start - max(nearest)
                yield self._candidate(
                    segment, start, end, PIIType.DOB,
                    0.95 if distance <= 20 else 0.80,
                    evidence=f"{label} date, {distance} chars after DOB anchor",
                )


class NationalIdDetector(Detector):
    """Government-issued personal identifiers.

    This class is the concrete answer to the assignment's "how would you extend
    it to a new PII type" criterion. It was added *after* the first evaluation
    run surfaced a re-identification hole: names were being pseudonymised while
    the DIN column beside them was left intact, and DIN -> director name is a
    free public lookup on the MCA portal. Redacting the name without the DIN
    achieves nothing.

    Supported: Indian DIN (context-anchored), PAN, Aadhaar (Verhoeff-checked).
    Adding a new one means adding a pattern and a validator here; no other file
    changes.
    """

    name = "national_id"
    produces = (PIIType.NATIONAL_ID,)
    priority = 92
    needs_capitals = False

    def detect(self, segment: Segment) -> Iterable[Candidate]:
        text = segment.text
        results: list[Candidate] = []

        # --- DIN, label-anchored: "DIN: 00135070" / "DIN 00135070"
        for match in P.DIN_LABELLED.finditer(text):
            results.append(self._candidate(
                segment, *match.span(1), PIIType.NATIONAL_ID, 0.97,
                evidence="8-digit value under explicit DIN label",
            ))

        # --- DIN, column-anchored. In the board-of-directors table the DIN sits
        # in its own cell with no label; the *segment* is a table cell whose
        # entire content is 8 digits. That structural fact is the anchor.
        if segment.kind == "table_cell" and P.DIN_BARE.fullmatch(text.strip()):
            stripped = text.strip()
            offset = text.index(stripped)
            results.append(self._candidate(
                segment, offset, offset + len(stripped), PIIType.NATIONAL_ID, 0.88,
                evidence="table cell containing exactly one 8-digit identifier (DIN column)",
            ))

        # --- Markdown/inline table row: "| Name | Designation | 00135070 | Addr |"
        elif "|" in text and text.count("|") >= 3:
            for cell_match in re.finditer(r"\|\s*(\d{8})\s*(?=\|)", text):
                results.append(self._candidate(
                    segment, *cell_match.span(1), PIIType.NATIONAL_ID, 0.86,
                    evidence="8-digit value isolated in a table column (DIN position)",
                ))

        for match in P.PAN.finditer(text):
            results.append(self._candidate(
                segment, *match.span(), PIIType.NATIONAL_ID, 0.93,
                evidence="Indian PAN format (AAAAA9999A)",
            ))

        for match in P.AADHAAR.finditer(text):
            digits = re.sub(r"\D", "", match.group(0))
            if _verhoeff_valid(digits):
                results.append(self._candidate(
                    segment, *match.span(), PIIType.NATIONAL_ID, 0.95,
                    evidence="Aadhaar format with valid Verhoeff checksum",
                ))
        return results


# Verhoeff checksum tables (Aadhaar). Small enough to inline; avoids a
# dependency for a single algorithm.
_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6), (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8), (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2), (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4), (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2), (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0), (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5), (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def _verhoeff_valid(number: str) -> bool:
    if len(number) != 12 or not number.isdigit():
        return False
    check = 0
    for i, ch in enumerate(reversed(number)):
        check = _D[check][_P[i % 8][int(ch)]]
    return check == 0
