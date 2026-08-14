"""Context-anchored (structural) detection.

The observation this detector is built on
-----------------------------------------
In a Red Herring Prospectus, most personal data does not appear in free prose.
It appears in **labelled fields** and **table columns**:

    **Contact person**: Lokesh Shah/ Soumavo Sarkar
    **Contact Person**: Eric Bacha/ Sachin Gawade/ Pravin Teli/ Siddharth Jadhav
    Sarthak Malvadkar is our Company Secretary and Compliance Officer
    | Name | Designation | DIN | Address |
    | Kushal Subbayya Hegde | Chairman and Executive Director | 00135070 | ... |

A statistical NER model is *worse* at these than at prose, because a table row
gives it no syntax to condition on. Yet the label itself is a near-perfect
signal: whatever follows "Contact Person:" is a person's name, by construction.

So this detector reads the document's own structure rather than guessing at its
semantics. On the supplied RHP it is the single largest recall contributor for
PERSON - it finds roughly twenty contact-person names that spaCy misses
entirely - and it does so at very high precision, because the label carries the
type.

It is also the mechanism that makes the tool *portable* to other document
types: adding support for a new form layout means adding a label pattern to
``FIELD_LABELS``, not retraining anything.
"""

from __future__ import annotations

import re
from typing import Iterable

from ..models import Candidate, PIIType, Segment
from . import patterns as P
from .base import Detector
from .person import looks_like_person

_TRIM = " \t|*:;,.-/\u2013\u2014"

#: label pattern -> (type, base confidence)
FIELD_LABELS: tuple[tuple[re.Pattern[str], PIIType, float], ...] = (
    (re.compile(r"contact\s+persons?\s*[:\-]", re.IGNORECASE), PIIType.PERSON, 0.93),
    (re.compile(r"\bname\s+of\s+(?:the\s+)?(?:contact|person|director|officer|"
                r"applicant|bidder|nominee)\s*[:\-]", re.IGNORECASE), PIIType.PERSON, 0.92),
    (re.compile(r"compliance\s+officer\s*[:\-]", re.IGNORECASE), PIIType.PERSON, 0.90),
    (re.compile(r"\bauthorised\s+signator(?:y|ies)\s*[:\-]", re.IGNORECASE), PIIType.PERSON, 0.90),
    (re.compile(r"\battention\s*[:\-]|\battn\.?\s*[:\-]", re.IGNORECASE), PIIType.PERSON, 0.88),
)

#: "X is our Company Secretary and Compliance Officer" - a role-predicate
#: construction that names a person before the label rather than after it.
ROLE_PREDICATE = re.compile(
    r"\b([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,3})\s+is\s+(?:our|the)\s+"
    r"(?:Company\s+Secretary|Compliance\s+Officer|Chief\s+[A-Z][a-z]+\s+Officer|"
    r"Managing\s+Director|Chairman|Chief\s+Executive|Whole[\s\-]time\s+Director|"
    r"Independent\s+Director|Executive\s+Director)",
)

#: Table header cells that identify what a column contains. Used to type the
#: cells of a markdown-style row.
_COLUMN_TYPES: tuple[tuple[re.Pattern[str], PIIType], ...] = (
    (re.compile(r"^\s*\**\s*names?\s*\**\s*$", re.IGNORECASE), PIIType.PERSON),
    (re.compile(r"^\s*\**\s*din\s*\**\s*$", re.IGNORECASE), PIIType.NATIONAL_ID),
    (re.compile(r"^\s*\**\s*(?:residential\s+)?address\s*\**\s*$", re.IGNORECASE), PIIType.ADDRESS),
    (re.compile(r"^\s*\**\s*e-?mail(?:\s+address)?\s*\**\s*$", re.IGNORECASE), PIIType.EMAIL),
)


class ContextAnchoredDetector(Detector):
    name = "context_anchored"
    produces = (PIIType.PERSON, PIIType.ADDRESS, PIIType.NATIONAL_ID)
    priority = 85
    needs_capitals = True

    #: How far after a label to read the value.
    _VALUE_WINDOW = 120

    def detect(self, segment: Segment) -> Iterable[Candidate]:
        text = segment.text
        yield from self._labelled_fields(segment, text)
        yield from self._role_predicates(segment, text)
        yield from self._director_rows(segment, text)

    # ------------------------------------------------------------------
    def _labelled_fields(self, segment: Segment, text: str) -> Iterable[Candidate]:
        for pattern, pii_type, confidence in FIELD_LABELS:
            for match in pattern.finditer(text):
                value_start = match.end()
                window = text[value_start: value_start + self._VALUE_WINDOW]
                # The value ends at the next label, pipe, or double-newline.
                cut = re.search(
                    r"\*\*|\||\b(?:SEBI|CIN|Telephone|Email|E-mail|Website|Tel)\b\s*[:\-]",
                    window,
                )
                if cut:
                    window = window[: cut.start()]
                yield from self._emit_names(segment, value_start, window, confidence)

    def _emit_names(
        self, segment: Segment, base: int, window: str, confidence: float
    ) -> Iterable[Candidate]:
        """Split a value like 'Eric Bacha/ Sachin Gawade/ Pravin Teli' into names."""
        for part in re.split(r"\s*(?:/|,|\band\b|&)\s*", window):
            stripped = part.strip(_TRIM)
            if not stripped:
                continue
            offset = window.find(part)
            if offset < 0:
                continue
            lead = len(part) - len(part.lstrip(_TRIM))
            start = base + offset + lead
            end = start + len(stripped)
            # A label-anchored value may be a single token ("Nuvama"); allow
            # 1-token names here because the label already established the type.
            ok, reason = looks_like_person(stripped, min_tokens=1)
            if not ok:
                continue
            yield self._candidate(
                segment, start, end, PIIType.PERSON, confidence,
                evidence=f"value of a person-typed field label ({reason})",
            )

    # ------------------------------------------------------------------
    def _role_predicates(self, segment: Segment, text: str) -> Iterable[Candidate]:
        for match in ROLE_PREDICATE.finditer(text):
            name = match.group(1)
            ok, _ = looks_like_person(name, min_tokens=2)
            if not ok:
                continue
            yield self._candidate(
                segment, *match.span(1), PIIType.PERSON, 0.91,
                evidence="subject of an officer-role predicate ('X is our <role>')",
            )

    # ------------------------------------------------------------------
    def _director_rows(self, segment: Segment, text: str) -> Iterable[Candidate]:
        """Type the cells of a Name/Designation/DIN/Address style table row.

        A row containing an 8-digit DIN in a middle column is, structurally, a
        director record: column 1 is a person and the last column is that
        person's *residential* address. Both are recovered here even when NER
        and the address tail-anchor would each fail on the row in isolation.
        """
        if "|" not in text or text.count("|") < 4:
            return
        # Cell boundaries with absolute offsets.
        cells: list[tuple[int, int, str]] = []
        cursor = 0
        for raw_cell in text.split("|"):
            start = cursor
            cursor += len(raw_cell) + 1
            stripped = raw_cell.strip()
            if stripped:
                offset = raw_cell.index(stripped)
                cells.append((start + offset, start + offset + len(stripped), stripped))

        if not any(re.fullmatch(r"\d{8}", c[2]) for c in cells):
            return  # not a director row

        for idx, (start, end, value) in enumerate(cells):
            if idx == 0:
                ok, _ = looks_like_person(value, min_tokens=2)
                if ok:
                    yield self._candidate(
                        segment, start, end, PIIType.PERSON, 0.94,
                        evidence="first cell of a row containing a DIN (director table)",
                    )
            elif re.search(r"\d{3}\s?\d{3}", value) and len(value) > 25:
                yield self._candidate(
                    segment, start, end, PIIType.ADDRESS, 0.93,
                    evidence="address cell of a director table row (residential address)",
                )
