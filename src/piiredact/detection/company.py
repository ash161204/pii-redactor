"""Company / organisation detection.

Company names are the hardest of the required categories, and the reason is
structural rather than technical: unlike an email or a card number, there is no
checksum and no closed grammar. "KSH International Limited" and "Nuvama" are
both companies; "Offer Price" and "Pune" are not; spaCy's ORG label makes all
four mistakes in both directions on this document.

The approach is to lead with a **deterministic** detector and use NER only to
fill gaps:

``CompanySuffixDetector``
    Matches a capitalised token run terminated by a legal-form suffix
    ("Private Limited", "LLP", "Family Trust", "N.A.", "Chartered
    Accountants"). This is near-perfect precision because the suffix *is* the
    legal signature of an incorporated entity, and it catches every company in
    the supplied document's front section: the eleven promoter entities, the
    two BRLMs, the six banks, the registrar, the auditors and the legal
    counsel. It also correctly claims "DHAULAGIRI FAMILY TRUST" and
    "WATERLOO INDUSTRIAL PARK VI PRIVATE LIMITED", which sit inside an
    all-caps *promoter* list next to human names and which spaCy labels PERSON.

``OrgNerDetector``
    Lower priority and lower confidence. Picks up suffix-less organisation
    names such as "Nuvama", "Trilegal", "I-Sec" and "Citibank N.A." that the
    deterministic rule cannot see, at the cost of needing the same domain
    stoplist gating as PERSON.

Where they overlap, the longer, higher-priority deterministic span wins - so
"Nuvama Wealth Management Limited" is preferred over the bare "Nuvama".
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..models import Candidate, PIIType, Segment
from . import patterns as P
from .base import Detector
from .person import _SpacyEngine

_TRIM = " \t|*:;,.-&\u2013"

#: Organisation-like strings that are public bodies / infrastructure rather
#: than commercially sensitive counterparties. Redacting "Securities and
#: Exchange Board of India" would make the document incomprehensible without
#: protecting anyone. This is a policy choice, stated in the README, and it is
#: overridable in configs/policies/allowlist.txt.
PUBLIC_BODIES = frozenset(
    s.lower() for s in (
        "Securities and Exchange Board of India", "SEBI",
        "Registrar of Companies", "Reserve Bank of India", "RBI",
        "Ministry of Corporate Affairs", "Government of India",
        "National Stock Exchange of India Limited", "BSE Limited",
        "NSE", "BSE", "Stock Exchanges", "Income Tax Department",
        "Supreme Court of India", "High Court",
        "Institute of Chartered Accountants of India",
        "Companies Act", "Central Processing Centre",
    )
)


#: Tokens that carry no identifying content. A "company name" whose only
#: distinguishing words come from this list is a generic noun phrase
#: ("the Company", "Short Term Bank", "Proposed Capital Expenditure"), not an
#: entity. Measured from false positives on the supplied document.
GENERIC_TOKENS = frozenset(
    (
        "the", "a", "an", "our", "its", "their", "his", "her", "of", "and",
        "or", "for", "to", "in", "on", "by", "with", "such", "said", "other",
        "others", "certain", "various", "relevant", "applicable", "respective",
        "above", "below", "aforesaid", "short", "long", "term", "medium",
        "proposed", "existing", "new", "total", "net", "gross", "capital",
        "expenditure", "working", "fixed", "current", "non", "sub", "inter",
        "intra", "pre", "post", "domestic", "foreign", "indian", "public",
        "private", "listed", "unlisted", "material", "principal", "general",
        "facility", "facilities", "bank", "banks", "account", "accounts",
    )
)


#: A legal-form suffix followed by a conjunction: the boundary between two
#: run-together company names.
_TRAILING_CONJUNCTION = re.compile(
    r"(?:" + "|".join(re.escape(x) for x in
                      ("Limited", "Ltd", "LLP", "Trust", "Bank", "Associates", "HUF"))
    + r")\s+(?:and|&|,)\s+", re.IGNORECASE
)


def _is_public_body(name: str) -> bool:
    low = name.strip(_TRIM).lower()
    if low in PUBLIC_BODIES:
        return True
    # Match both directions: a detector may clip a public body's name
    # ("Reserve Bank" from "Reserve Bank of India") or extend past it.
    for body in PUBLIC_BODIES:
        if len(body) > 12 and low.startswith(body):
            return True
        if len(low) >= 10 and body.startswith(low):
            return True
    return False


class CompanySuffixDetector(Detector):
    """Deterministic legal-form matching. High precision, high priority."""

    name = "company_suffix"
    produces = (PIIType.COMPANY,)
    priority = 75
    needs_capitals = True

    def detect(self, segment: Segment) -> Iterable[Candidate]:
        text = segment.text
        if not any(ch.isupper() for ch in text):
            return
        for match in P.COMPANY_BY_SUFFIX.finditer(text):
            start, end = match.span(1)
            name = match.group(1)
            lead = len(name) - len(name.lstrip(_TRIM))
            trail = len(name) - len(name.rstrip(_TRIM))
            start += lead
            end -= trail
            name = text[start:end]
            # "Broad Family Trust and Dhaulagiri Family Trust" is two entities
            # the pattern ran together. If a legal suffix appears before an
            # "and", the span covers more than one company; take the tail only,
            # and let the earlier one be matched by its own iteration.
            conjunction = _TRAILING_CONJUNCTION.search(name)
            if conjunction:
                start += conjunction.end()
                name = text[start:end]

            if len(name) < 4 or _is_public_body(name):
                continue
            # A bare suffix with no distinguishing name ("the Company Limited")
            # is document vocabulary, not an entity.
            tokens = name.split()
            if len(tokens) < 2:
                continue
            # The suffix itself carries no identity. Strip it and require at
            # least one token that actually names something.
            body = [t for t in tokens if t.lower().strip(".,&") not in GENERIC_TOKENS]
            informative = [
                t for t in body
                if t.lower().strip(".,&") not in P.ORG_MARKERS
                and t.lower() not in P.DOMAIN_STOPWORDS
            ]
            if not informative:
                continue
            confidence = 0.94 if len(name.split()) >= 3 else 0.86
            yield self._candidate(
                segment, start, end, PIIType.COMPANY, confidence,
                evidence="capitalised run terminated by legal-form suffix",
            )


class OrgNerDetector(Detector):
    """spaCy ORG, gated by the same stoplist that gates PERSON."""

    name = "org_ner"
    produces = (PIIType.COMPANY,)
    priority = 55
    needs_capitals = True

    def __init__(self, settings) -> None:
        super().__init__(settings)
        self.engine = _SpacyEngine.get(settings.spacy_model)

    def detect(self, segment: Segment) -> Iterable[Candidate]:
        if not self.engine.available:
            return
        text = segment.text
        for raw, start, _end, label in self.engine.entities(text):
            if label != "ORG":
                continue
            name = raw.strip(_TRIM)
            if not name:
                continue
            offset = start + (len(raw) - len(raw.lstrip(_TRIM)))
            end_adj = offset + len(name)
            low = name.lower()
            if low in P.DOMAIN_STOPWORDS or _is_public_body(name):
                continue
            if len(name) < 3 or any(ch in name for ch in "@|₹$"):
                continue
            if not name[0].isupper():
                continue
            # A single generic capitalised word is usually a mislabelled
            # heading ("Offer", "Registrar"); require either a legal marker,
            # multiple tokens, or an all-caps acronym of length >= 3.
            tokens = name.split()
            has_marker = any(t.lower().rstrip(".,") in P.ORG_MARKERS for t in tokens)

            # A bare uppercase acronym is an abbreviation, not a company name.
            # "CIN", "NSE", "RoC" are all mislabelled ORG by spaCy here.
            if len(tokens) == 1 and name.isupper() and len(name) <= 5 and not has_marker:
                continue
            if len(tokens) == 1 and not has_marker:
                continue
            # A span that is *only* a legal marker ("LLP", "Limited") names
            # nothing.
            if all(t.lower().rstrip(".,") in P.ORG_MARKERS for t in tokens):
                continue
            # A span made entirely of role nouns is a class of people
            # ("Executive Directors", "Statutory Auditors"), not an entity.
            if all(
                t.lower().rstrip(".,") in P.ROLE_WORDS or t.lower() in GENERIC_TOKENS
                for t in tokens
            ):
                continue
            # A span containing a comma or exceeding six tokens is a list or a
            # clause that the model over-extended across, not one entity:
            # "Mutual Funds, Life Insurance Companies and Pension Funds".
            if any(ch in name for ch in ",/;") or len(tokens) > 6:
                continue
            # Statute titles ("Callings and Employment Act") and section
            # captions ("Capital Structure - Equity Share") are document
            # structure, not organisations.
            if re.search(r"\b(?:Act|Rules|Regulations|Code|Bill)\b$", name):
                continue
            if " - " in name or name.endswith(("(", "-")):
                continue
            # A person-shaped span with no legal marker is a person the ORG
            # model mislabelled ("Rakhi Girija Shetty"). Declining it here lets
            # the PERSON path claim it instead of splitting the entity in two.
            if not has_marker:
                from .person import looks_like_person

                person_shaped, _ = looks_like_person(name, min_tokens=2)
                if person_shaped:
                    continue
            body = [t for t in tokens if t.lower().strip(".,&") not in GENERIC_TOKENS]
            if not body:
                continue
            confidence = 0.80 if has_marker else 0.62
            yield self._candidate(
                segment, offset, end_adj, PIIType.COMPANY, confidence,
                evidence=f"spaCy ORG, gated (legal_marker={has_marker})",
            )
