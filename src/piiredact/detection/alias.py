"""Second-pass alias expansion - cross-signal reinforcement.

The recall hole this closes
---------------------------
First-pass detection finds "Kushal Subbayya Hegde" (21 occurrences). It does
*not* reliably find the same person written as "Kushal Hegde" (7 occurrences),
"KUSHAL HEGDE" (3), "Rajesh Hegde" (5), "Rohit Hegde" (4) or "Pushpa Hegde".
spaCy sometimes catches these and sometimes does not, and there is no rule that
distinguishes "Rajesh Hegde" from any other capitalised bigram.

But once "Rajesh Kushal Hegde" is a *confirmed* entity, "Rajesh Hegde" is no
longer a guess - it is a predictable contraction of a known name. The
information needed to find it was produced by an earlier stage of the same
pipeline. A single-pass architecture throws that information away.

The second mechanism is **identifier-to-name correlation**. The document
contains ``Sarthak.malvadkar@kshinterantional.com``. The email is detected
deterministically at confidence 0.99. Its local part decomposes into
``sarthak`` + ``malvadkar``, which matches a confirmed PERSON entity. That
correlation does two things:

* it raises confidence in the person entity (two independent signals agree),
* it licenses redacting the bare surname "Malvadkar" wherever it appears.

Precision safeguards
--------------------
Alias expansion is the highest-risk stage in the pipeline: an over-eager alias
turns a common word into a redaction. Four guards:

1.  Only surnames/given names **>= 4 characters** are expanded.
2.  A token that appears in the domain stoplist, or that occurs more than
    ``max_document_frequency`` times, is refused - a "name" appearing 400 times
    is a document term, not a person.
3.  Single-token aliases must match with word boundaries and initial capital.
4.  Aliases are proposed as *candidates* at reduced confidence (0.80), not
    forced replacements, so they still pass through negative-control gating and
    overlap resolution like everything else.
"""

from __future__ import annotations

import re
from typing import Iterable

from ..logging_setup import get_logger
from ..models import Candidate, PIIType, Segment
from . import patterns as P
from .base import SecondPassDetector

log = get_logger("detect.alias")

_MIN_TOKEN_LEN = 4
#: A surface form occurring more often than this across the document is
#: vocabulary, not a name. Tuned on the RHP: the most frequent genuine person
#: surface form ("Kushal Subbayya Hegde") occurs 21 times.
_MAX_DOC_FREQUENCY = 120


class AliasExpansionDetector(SecondPassDetector):
    name = "alias_expansion"
    produces = (PIIType.PERSON, PIIType.COMPANY)
    priority = 65
    needs_capitals = True

    def detect_with_context(self, segment: Segment, context: dict) -> Iterable[Candidate]:
        aliases: dict[str, tuple[PIIType, float, str]] = context.get("aliases", {})
        if not aliases:
            return
        text = segment.text
        for alias, (pii_type, confidence, reason) in aliases.items():
            for match in re.finditer(rf"(?<![\w@.]){re.escape(alias)}(?![\w@.])", text):
                yield self._candidate(
                    segment, *match.span(), pii_type, confidence,
                    evidence=f"alias of a confirmed entity ({reason})",
                )

    # ------------------------------------------------------------------
    @staticmethod
    def build_alias_table(
        entities: list, document_text: str, settings
    ) -> dict[str, tuple[PIIType, float, str]]:
        """Derive redactable alias surface forms from confirmed entities.

        Returns ``{alias: (type, confidence, reason)}``. Called once between
        pass 1 and pass 2 by the orchestrator.
        """
        from ..ingestion.base import canonical_key

        lowered = document_text.lower()
        table: dict[str, tuple[PIIType, float, str]] = {}
        known_full = {canonical_key(e.canonical) for e in entities}

        # --- Person name contractions -------------------------------------
        person_tokens: dict[str, str] = {}  # token -> canonical entity name
        for entity in entities:
            if entity.type is not PIIType.PERSON:
                continue
            tokens = [t for t in entity.canonical.split() if len(t) >= _MIN_TOKEN_LEN]
            if len(tokens) < 2:
                continue
            first, last = tokens[0], tokens[-1]
            # "Kushal Subbayya Hegde" -> "Kushal Hegde", "KUSHAL HEGDE"
            for variant in (f"{first} {last}", f"{first} {last}".upper()):
                if canonical_key(variant) in known_full:
                    continue
                if _acceptable(variant, lowered):
                    table[variant] = (
                        PIIType.PERSON, 0.86,
                        "given+family contraction of a confirmed full name",
                    )
            for token in (first, last):
                person_tokens.setdefault(token, entity.canonical)

        # --- Email local part <-> person name correlation -----------------
        for entity in entities:
            if entity.type is not PIIType.EMAIL:
                continue
            local = entity.canonical.split("@")[0]
            parts = [p for p in re.split(r"[._\-0-9]+", local) if len(p) >= _MIN_TOKEN_LEN]
            if len(parts) < 2:
                continue
            titled = " ".join(p.capitalize() for p in parts)
            if canonical_key(titled) in known_full:
                continue
            if _acceptable(titled, lowered):
                table[titled] = (
                    PIIType.PERSON, 0.84,
                    "person name reconstructed from a confirmed email local part",
                )

        # --- Bare surnames of confirmed people ----------------------------
        # Off by default: see Thresholds.alias_bare_tokens for the measured
        # precision cost and why the capability is kept but disabled.
        if not getattr(settings.thresholds, "alias_bare_tokens", False):
            log.info("alias_table_built", extra={
                "aliases": len(table),
                "bare_tokens": "disabled by thresholds.alias_bare_tokens",
            })
            return table

        for token, source in person_tokens.items():
            if token.lower() in P.DOMAIN_STOPWORDS:
                continue
            if not _acceptable(token, lowered, single_token=True):
                continue
            table.setdefault(
                token,
                (PIIType.PERSON, 0.80, f"bare name token of a confirmed person"),
            )

        # --- Company short forms ------------------------------------------
        for entity in entities:
            if entity.type is not PIIType.COMPANY:
                continue
            tokens = entity.canonical.split()
            # "Nuvama Wealth Management Limited" -> "Nuvama"
            if len(tokens) >= 3 and len(tokens[0]) >= 5 and tokens[0].lower() not in P.DOMAIN_STOPWORDS:
                short = tokens[0]
                if _acceptable(short, lowered, single_token=True):
                    table.setdefault(
                        short,
                        (PIIType.COMPANY, 0.78, "leading token of a confirmed company name"),
                    )

        log.info("alias_table_built", extra={
            "aliases": len(table),
            "person_aliases": sum(1 for v in table.values() if v[0] is PIIType.PERSON),
        })
        return table


def _acceptable(alias: str, lowered_document: str, single_token: bool = False) -> bool:
    """Reject aliases that would damage precision."""
    if len(alias) < _MIN_TOKEN_LEN:
        return False
    if alias.lower() in P.DOMAIN_STOPWORDS:
        return False
    if single_token and not alias[0].isupper():
        return False
    if any(ch.isdigit() for ch in alias):
        return False
    occurrences = lowered_document.count(alias.lower())
    if occurrences == 0 or occurrences > _MAX_DOC_FREQUENCY:
        return False
    return True
