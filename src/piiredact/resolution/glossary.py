"""Document-derived negative controls: harvesting the prospectus's own glossary.

The problem this solves
-----------------------
After the first evaluation run, PERSON precision was acceptable but COMPANY
precision was poor. Inspecting the actual false positives showed they were not
random - they were almost all **defined terms**::

    Promoter Group          Red Herring Prospectus     Designated Intermediaries
    Non-Institutional Investors                        ASBA Forms
    Registered Office       Equity Shares              Working Days
    Parents Branch          Rajesh Branch              Sangeeta Branch
    Supa Facility           ICDR Master Circular       UPI ID

These are capitalised throughout the document, which is exactly the signal
spaCy's ORG model keys on, and they are indistinguishable from company names by
shape alone. Hand-writing them into a stoplist would work for *this* document
and fail on the next one.

The insight
-----------
A Red Herring Prospectus is legally required to open with a
"DEFINITIONS AND ABBREVIATIONS" section that enumerates its own defined terms
in ``| Term | Description |`` tables. The document therefore *ships a
machine-readable list of the capitalised phrases that are vocabulary rather
than entities*. Harvesting it turns a per-document stoplist into a general
mechanism: the same code produces the right gazetteer for any SEBI-format
prospectus, and degrades to a no-op on documents that have no glossary.

The exception that matters
--------------------------
Some defined terms *are* real entities:

    | Corporate Promoter | Waterloo Industrial Park VI Private Limited |
    | Industry Data Provider | CARE Analytics and Advisory Private Limited |

so the veto is skipped for any term carrying a legal-form suffix
("Limited", "Trust", "LLP", "Bank", "N.A."). The term "Promoter Trusts" is
vetoed; the trusts it names are not.

Precision guard on the harvest itself
-------------------------------------
The board-of-directors table has the same two-column shape as a glossary table
and would poison the gazetteer with real director names. Harvesting is
therefore anchored on an explicit ``| Term | Description |`` header row and
stops at the end of that table, so only genuine glossary rows are collected.
"""

from __future__ import annotations

import re

from ..detection.patterns import COMPANY_SUFFIXES
from ..ingestion.base import canonical_key
from ..logging_setup import get_logger
from ..models import Document

log = get_logger("resolution.glossary")

#: The header row that opens a glossary table.
_HEADER = re.compile(
    r"^\|\s*\**\s*(?:term|abbreviation|acronym)s?\s*\**\s*\|"
    r"\s*\**\s*(?:description|meaning|definition|full\s+form)s?\s*\**\s*\|?\s*$",
    re.IGNORECASE,
)
_SEPARATOR = re.compile(r"^\|[\s\-|:]+\|?\s*$")
_ROW = re.compile(r"^\|([^|]{1,120})\|(.+)$")

_SUFFIX_RE = re.compile(
    r"(?:" + "|".join(re.escape(s) for s in sorted(COMPANY_SUFFIXES, key=len, reverse=True))
    + r")\s*$",
    re.IGNORECASE,
)

#: A harvested term shorter than this is too generic to veto safely.
_MIN_TERM_LEN = 3


class GlossaryHarvester:
    """Extracts defined terms from a document's definitions section."""

    def harvest(self, document: Document) -> set[str]:
        """Return canonical keys of defined terms that should never be entities."""
        terms: set[str] = set()
        in_table = False

        for segment in document.segments:
            text = segment.text.strip()

            if _HEADER.match(text):
                in_table = True
                continue
            if not in_table:
                continue
            if _SEPARATOR.match(text):
                continue
            if not text.startswith("|"):
                # Blank line or prose: the table has ended.
                in_table = False
                continue

            match = _ROW.match(text)
            if not match:
                in_table = False
                continue

            raw_term = match.group(1)
            description = match.group(2)
            # A glossary row has a substantive description. A one-word second
            # column means this is a data table, not a definitions table.
            if len(description.strip(" |*")) < 12:
                continue

            for variant in self._variants(raw_term):
                if self._vetoable(variant):
                    terms.update(normalised_keys(variant))

            # A short description is itself a defined phrase that will appear
            # capitalised in the body text. "| Rs./ Rupees/ INR | Indian Rupees |"
            # defines "Indian Rupees", which spaCy then labels ORG.
            short = description.strip(" |*")
            if len(short) <= 45 and self._vetoable(short) and " " in short:
                terms.update(normalised_keys(short))

        log.info("glossary_harvested", extra={"defined_terms": len(terms)})
        return terms

    @staticmethod
    def _variants(raw_term: str) -> list[str]:
        """Split 'KMP/ Key Managerial Personnel' and 'Board/ Board of Directors'."""
        cleaned = raw_term.strip(" *|")
        cleaned = re.sub(r"\s*\(s\)\s*$", "", cleaned)
        parts = [
            p.strip(" *()\u201c\u201d\"'")
            # Also split on " and ": the glossary writes
            # "Company Secretary/ CS and Compliance Officer" as one row, and
            # without this split "Compliance Officer" stays un-vetoed and is
            # proposed as a PERSON.
            for p in re.split(
                r"\s*/\s*|\s+or\s+|\s+and\s+", cleaned, flags=re.IGNORECASE
            )
        ]
        out: list[str] = []
        for part in parts:
            if part:
                out.append(part)
                # "Director(s)" also defines "Directors"
                if part.endswith(")"):
                    out.append(re.sub(r"[()]", "", part))
        return out

    @staticmethod
    def _vetoable(term: str) -> bool:
        if len(term) < _MIN_TERM_LEN:
            return False
        # Defined terms that are themselves incorporated entities stay
        # redactable - the glossary names them, it does not neutralise them.
        if _SUFFIX_RE.search(term):
            return False
        # A term must be capitalised to have been confusable with an entity.
        if not any(ch.isupper() for ch in term):
            return False
        return True


#: Leading determiners that a detector may absorb into a span ("the Company",
#: "of the Company") but which are not part of the defined term itself.
_LEADING = re.compile(r"^(?:the|our|its|their|a|an|of the|of our)\s+")


def normalised_keys(value: str) -> set[str]:
    """Canonical keys for a term, tolerant of plural and determiner variation.

    Detectors do not reproduce a defined term verbatim. spaCy proposes
    "Anchor Investors" where the glossary defines "Anchor Investor", and
    "of the Company" where the glossary defines "Company". Matching only the
    exact string leaves most of the vocabulary false positives in place, so the
    key set covers singular/plural and determiner-stripped forms.
    """
    base = canonical_key(value)
    if not base:
        return set()
    keys = {base}
    stripped = _LEADING.sub("", base).strip()
    if stripped:
        keys.add(stripped)
    for key in list(keys):
        tokens = key.split()
        if not tokens:
            continue
        last = tokens[-1]
        if last.endswith("ies") and len(last) > 4:
            keys.add(" ".join(tokens[:-1] + [last[:-3] + "y"]))
        elif last.endswith("s") and not last.endswith("ss") and len(last) > 3:
            keys.add(" ".join(tokens[:-1] + [last[:-1]]))
        else:
            keys.add(" ".join(tokens[:-1] + [last + "s"]))
            if last.endswith("y"):
                keys.add(" ".join(tokens[:-1] + [last[:-1] + "ies"]))
    return {k for k in keys if k}


def glossary_veto_predicate(defined_terms: set[str]):
    """Build a predicate used by the pipeline to veto PERSON/COMPANY spans.

    Matching is on the canonical key, so 'Promoter Group', 'PROMOTER GROUP' and
    'Promoter  Group' are all vetoed by one harvested entry.
    """

    def is_defined_term(value: str) -> bool:
        return bool(normalised_keys(value) & defined_terms)

    return is_defined_term


def matches_defined_term(value: str, defined_terms: set[str]) -> bool:
    """Exact, plural-tolerant, or head-truncated match against the glossary.

    The head-truncation arm exists because detectors routinely clip the leading
    token of a defined term: spaCy proposes "ICDR Master Circular" where the
    glossary defines "SEBI ICDR Master Circular". Requiring the clipped form to
    be at least two tokens and twelve characters keeps this from over-firing.
    """
    keys = normalised_keys(value)
    if keys & defined_terms:
        return True
    for key in keys:
        if len(key) < 12 or len(key.split()) < 2:
            continue
        for defined in defined_terms:
            if defined.endswith(" " + key) or key.endswith(" " + defined):
                return True
    return False
