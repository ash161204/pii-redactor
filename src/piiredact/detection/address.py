"""Physical / mailing address detection.

Why anchor on the tail
----------------------
Addresses have no reliable *start* marker. "801-804, Wing A, Building No. 3
Inspire BKC G Block, Bandra Kurla Complex, Bandra East, Mumbai - 400 051
Maharashtra, India" could begin at any of five places, and a left-to-right
scanner has no way to know where the surrounding prose stops and the address
begins.

The *end*, however, is almost perfectly regular in Indian corporate documents:

    ... <locality> - <6-digit PIN> <State>, India

All eighteen addresses in the supplied RHP terminate in that signature, and
nothing else in the document does. So the detector anchors on the tail and
expands leftwards, stopping at a sentence boundary, a label ("Telephone:",
"Email:"), a table-cell pipe, or a configurable token budget.

This gets high precision essentially for free, and it produces *whole*
addresses rather than fragments - which matters, because a partially redacted
address ("[REDACTED] - 411 004 Maharashtra, India") is still enough to
re-identify a director when combined with the rest of the document.

Subtype tagging
---------------
Each address is tagged personal or corporate. Director residential addresses
("12 Buena Monte, NCL co-operative housing society, Panchvati, Pashan") are
personal PII in the strict sense; a company's registered office is a matter of
public record. The distinction is preserved so that
``address_policy.redact_corporate: false`` is a meaningful configuration for a
user who wants a readable document, and it is *reported separately* in the
evaluation so the two are never conflated.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..models import Candidate, PIIType, Segment
from . import patterns as P
from .base import Detector

#: Left-hand stop markers: where an address cannot extend past.
_STOP = re.compile(
    r"(?:\*\*|\|"
    r"|(?:tele\s?phone|e-?mail|website|contact\s+person|fax|cin|sebi|din"
    r"|firm\s+registration|peer\s+review|telephone)\s*[:\-]"
    r"|(?<![A-Z])\.\s"
    r"|(?:is|are|at|of|to|from|see|and)\s+(?:our|the|its|his|her|their)\s)",
    re.IGNORECASE,
)

#: Labels that make an address personal rather than corporate.
_PERSONAL_CONTEXT = re.compile(
    r"(?:residential|resides?|residence|director|promoter|his\s+address|"
    r"her\s+address|permanent\s+address|home\s+address)",
    re.IGNORECASE,
)
_CORPORATE_CONTEXT = re.compile(
    r"(?:registered\s+office|corporate\s+office|branch|head\s+office|"
    r"principal\s+place|business\s+address|office\s+of)",
    re.IGNORECASE,
)

_MARKER_RE = re.compile(
    "|".join(re.escape(m) for m in sorted(P.ADDRESS_MARKERS, key=len, reverse=True)),
    re.IGNORECASE,
)

#: Maximum characters an address may extend backwards from its PIN anchor.
#: The longest address in the supplied document is 178 characters.
_MAX_BACK = 260

#: How an address line begins: a street number ("801-804,"), a unit code
#: ("C-101,", "A-259,"), an ordinal floor ("5th Floor"), or an explicit unit
#: designation. Anchoring on the opener is what keeps this rule from firing on
#: arbitrary numeric table rows.
_LINE_OPENER = re.compile(
    r"^(?:"
    r"\d{1,5}(?:\s?[-/]\s?\d{1,5})*\s*,"
    r"|[A-Z]\s?-\s?\d{1,4}\s*,"
    r"|\d{1,3}(?:st|nd|rd|th)\s+Floor"
    r"|(?:Ground|First|Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth|Ninth|Tenth)\s+Floor"
    r"|(?:Plot|Flat|Unit|Gat|Survey|Shop|Office|Wing|Tower|Building|Block|House|Villa)\b"
    r"|S\.\s?no\.?"
    r")",
    re.IGNORECASE,
)
_UNIT_OPENER = re.compile(r"^(?:[A-Z]\s?-\s?\d{1,4}|\d{1,5})\s*,", re.IGNORECASE)

#: Vocabulary that marks a line as financial data rather than a postal address.
_FINANCIAL_LINE = re.compile(
    r"(?:₹|Rs\.?\s|INR|USD|\$"
    r"|\b(?:[Ss]hares?|[Ee]quity|million|billion|crore|lakh|face\s+value"
    r"|aggregating|premium|capital|nominal|paid[\s-]?up|subscribed"
    r"|allot(?:ted|ment)?|per\s+cent|%)\b)"
)
#: Minimum plausible length; guards against "- 411 004" alone being called an
#: address.
_MIN_LEN = 18


class AddressDetector(Detector):
    name = "address_structural"
    produces = (PIIType.ADDRESS,)
    priority = 70
    needs_capitals = True

    def detect(self, segment: Segment) -> Iterable[Candidate]:
        text = segment.text
        emitted_spans: list[tuple[int, int]] = []
        for candidate in self._pin_anchored(segment, text):
            emitted_spans.append((candidate.start, candidate.end))
            yield candidate
        yield from self._continuation_line(segment, text, emitted_spans)

    def _continuation_line(
        self, segment: Segment, text: str, taken: list[tuple[int, int]]
    ) -> Iterable[Candidate]:
        """Address lines that carry no PIN code of their own.

        In the DOCX, a postal address is frequently split across consecutive
        paragraphs::

            801-804, Wing A, Building No. 3 Inspire BKC G Block, Bandra Kurla Complex
            Bandra East, Mumbai - 400 051 Maharashtra, India

        Only the second line has the PIN tail the primary rule anchors on, so
        the first line - the part carrying the building and street - was being
        missed entirely. That is the worst kind of miss: the redacted document
        would show a fake city and a real street address.

        This rule recognises a line that *opens* like an address (a street
        number, a unit designation, an ordinal floor) and carries locality
        markers, without requiring a PIN. It is scored lower than the
        PIN-anchored rule because it is genuinely weaker evidence.
        """
        stripped = text.strip()
        if len(stripped) > 130 or len(stripped) < 12:
            return
        if not _LINE_OPENER.match(stripped):
            return
        # A share count opens exactly like a street number
        # ("56,818,200 Equity Shares of face value of Rs 5 each" vs
        #  "801-804, Wing A, Building No. 3"), so the opener alone is not
        # enough. Financial vocabulary vetoes the line outright: redacting a
        # share count would corrupt the financial substance of a prospectus,
        # which is a worse failure than missing one address line.
        if _FINANCIAL_LINE.search(stripped):
            return
        offset = text.index(stripped)
        end = offset + len(stripped)
        if any(s < end and offset < e for s, e in taken):
            return

        markers = len({m.group(0).lower() for m in _MARKER_RE.finditer(stripped)})
        commas = stripped.count(",")
        # Two independent locality markers, or one marker plus comma-separated
        # structure. A bare "5. 100 530.00" table row satisfies neither.
        if markers >= 2 or (markers >= 1 and commas >= 1):
            confidence = 0.78 if markers >= 2 else 0.72
        elif markers >= 1 and _UNIT_OPENER.match(stripped):
            confidence = 0.70
        else:
            return

        yield self._candidate(
            segment, offset, end, PIIType.ADDRESS, confidence,
            evidence=(
                f"address continuation line (no PIN in this segment); "
                f"{markers} marker(s), {commas} comma(s)"
            ),
        )

    def _pin_anchored(self, segment: Segment, text: str) -> Iterable[Candidate]:
        if not re.search(r"\d{3}\s?\d{3}", text):
            return

        emitted: list[tuple[int, int]] = []
        for match in P.ADDRESS_TAIL.finditer(text):
            tail_start, tail_end = match.span()
            tail = match.group(0)
            # Require the tail to actually contain a PIN code, not just a state.
            if not re.search(r"\d{3}\s?\d{3}", tail):
                continue
            start = self._expand_left(text, tail_start)
            end = tail_end
            # Trim trailing separators.
            while end > start and text[end - 1] in " ,;-\u2013":
                end -= 1
            if end - start < _MIN_LEN:
                continue
            if any(s < end and start < e for s, e in emitted):
                continue

            span_text = text[start:end]
            markers = len(set(m.group(0).lower() for m in _MARKER_RE.finditer(span_text)))
            has_state = any(s.lower() in span_text.lower() for s in P.INDIAN_STATES)

            if markers == 0 and not has_state:
                continue

            subtype = self._classify(text, start)
            if subtype == "corporate" and not self.settings.address_policy.redact_corporate:
                continue
            if subtype == "personal" and not self.settings.address_policy.redact_personal:
                continue

            confidence = 0.70 + 0.06 * min(markers, 3) + (0.08 if has_state else 0.0)
            emitted.append((start, end))
            yield self._candidate(
                segment, start, end, PIIType.ADDRESS, min(confidence, 0.96),
                evidence=(
                    f"PIN+state tail anchor; {markers} locality marker(s); "
                    f"subtype={subtype}"
                ),
            )

    def _expand_left(self, text: str, anchor: int) -> int:
        """Walk left from the PIN anchor to the nearest hard boundary."""
        window_start = max(0, anchor - _MAX_BACK)
        window = text[window_start:anchor]
        boundary = window_start
        for match in _STOP.finditer(window):
            boundary = max(boundary, window_start + match.end())
        candidate = text[boundary:anchor]
        # Skip leading whitespace and separators left by the boundary match.
        offset = len(candidate) - len(candidate.lstrip(" \t|*:,-\u2013"))
        start = boundary + offset
        # If the remaining text starts mid-sentence with a lowercase word,
        # advance to the first capitalised or numeric token - addresses start
        # with a number, a house name or a locality.
        remainder = text[start:anchor]
        first = re.search(r"[A-Z0-9]", remainder)
        if first and first.start() < 40:
            start += first.start()
        return start

    @staticmethod
    def _classify(text: str, start: int) -> str:
        left = text[max(0, start - 160): start]
        if _PERSONAL_CONTEXT.search(left):
            return "personal"
        if _CORPORATE_CONTEXT.search(left):
            return "corporate"
        return "unclassified"
