"""Entity linking: many surface forms, one referent, one pseudonym.

This is the stage that turns *redaction* into *pseudonymisation*.

Consider what independent per-occurrence replacement produces::

    Input   Kushal Subbayya Hegde is the Chairman.
            Kushal Hegde holds 26,704,570 shares.
            KUSHAL SUBBAYYA HEGDE is a Promoter Selling Shareholder.

    Naive   John Doe is the Chairman.
            Peter Parker holds 26,704,570 shares.
            MICHAEL SMITH is a Promoter Selling Shareholder.

The naive output has destroyed the fact that these are one person. A reader can
no longer follow the shareholding, an analyst can no longer reconcile the
promoter tables, and any downstream analytics on the redacted document is
wrong. That defeats the actual business purpose of pseudonymisation, which is
to remove identity while preserving structure.

Linking rules
-------------
* Exact match on the canonical key (case- and punctuation-insensitive).
* Containment for person names: "Kushal Hegde" links to "Kushal Subbayya
  Hegde" when the shorter form's tokens are an ordered subset of the longer
  form's and it shares the family-name token. Requiring the *last* token to
  match prevents "Rajesh Kushal Hegde" and "Kushal Subbayya Hegde" - two
  different people who share a token - from being merged.
* Email/phone are linked by exact normalised value only. Two similar emails are
  two identifiers; guessing otherwise would silently merge distinct people.
* Company forms link on a normalised key with the legal suffix stripped, so
  "KSH International Limited" and "KSH International Private Limited" (the same
  entity before and after conversion, both present in the document) unify.

The canonical form is the *longest* observed surface form, because that is the
one that carries the most information and therefore the safest thing to derive
a pseudonym from.
"""

from __future__ import annotations

import re
from collections import defaultdict

from ..ingestion.base import canonical_key
from ..logging_setup import get_logger
from ..models import Candidate, Entity, PIIType
from ..detection.patterns import COMPANY_SUFFIXES

log = get_logger("resolution.linker")

_SUFFIX_STRIP = re.compile(
    r"\s*(?:" + "|".join(re.escape(s.lower()) for s in
                         sorted(COMPANY_SUFFIXES, key=len, reverse=True)) + r")\s*$"
)


def _company_key(name: str) -> str:
    key = canonical_key(name)
    for _ in range(3):  # "KSH International Private Limited" -> strip twice
        stripped = _SUFFIX_STRIP.sub("", key).strip()
        if stripped == key or not stripped:
            break
        key = stripped
    return key or canonical_key(name)


class EntityLinker:
    def link(self, candidates: list[Candidate]) -> tuple[list[Entity], dict[str, str]]:
        """Group accepted candidates into entities.

        Returns ``(entities, candidate_key -> entity_id)`` where
        ``candidate_key`` is ``"{segment_id}:{start}:{end}"``.
        """
        by_type: dict[PIIType, list[Candidate]] = defaultdict(list)
        for candidate in candidates:
            by_type[candidate.type].append(candidate)

        entities: list[Entity] = []
        assignment: dict[str, str] = {}
        counters: dict[PIIType, int] = defaultdict(int)

        for pii_type, group in by_type.items():
            clusters = self._cluster(pii_type, group)
            for members in clusters:
                counters[pii_type] += 1
                canonical = max((m.text for m in members), key=len)
                entity_id = f"{pii_type.value}_{counters[pii_type]:03d}"
                surface_forms = sorted({m.text for m in members})
                entity = Entity(
                    entity_id=entity_id,
                    type=pii_type,
                    canonical=canonical,
                    surface_forms=surface_forms,
                    occurrences=len(members),
                    confidence=max(m.confidence for m in members),
                )
                entities.append(entity)
                for member in members:
                    assignment[f"{member.segment_id}:{member.start}:{member.end}"] = entity_id

        log.info("entities_linked", extra={
            "entities": len(entities),
            "occurrences": len(candidates),
            "by_type": {t.value: counters[t] for t in counters},
        })
        return entities, assignment

    # ------------------------------------------------------------------
    def _cluster(self, pii_type: PIIType, group: list[Candidate]) -> list[list[Candidate]]:
        key_fn = self._key_function(pii_type)
        buckets: dict[str, list[Candidate]] = defaultdict(list)
        for candidate in group:
            buckets[key_fn(candidate.text)].append(candidate)

        if pii_type is not PIIType.PERSON:
            return list(buckets.values())

        # Person names get a second merge pass for name contractions.
        keys = sorted(buckets, key=lambda k: -len(k.split()))
        merged: dict[str, str] = {}
        for short in keys:
            for long in keys:
                if short == long or long in merged:
                    continue
                if self._is_contraction(short, long):
                    merged[short] = long
                    break

        clusters: dict[str, list[Candidate]] = defaultdict(list)
        for key, members in buckets.items():
            target = key
            seen = set()
            while target in merged and target not in seen:
                seen.add(target)
                target = merged[target]
            clusters[target].extend(members)
        return list(clusters.values())

    @staticmethod
    def _key_function(pii_type: PIIType):
        if pii_type is PIIType.COMPANY:
            return _company_key
        if pii_type is PIIType.EMAIL:
            return lambda s: s.strip().lower()
        if pii_type is PIIType.PHONE:
            return lambda s: re.sub(r"\D", "", s)[-10:] or s.strip()
        return canonical_key

    @staticmethod
    def _is_contraction(short_key: str, long_key: str) -> bool:
        """True when ``short_key`` is a contraction of ``long_key``.

        "kushal hegde" ⊂ "kushal subbayya hegde"  -> True
        "kushal hegde" ⊄ "rajesh kushal hegde"    -> False (family name differs)
        """
        short = short_key.split()
        long = long_key.split()
        if len(short) < 2 or len(short) >= len(long):
            return False
        if short[-1] != long[-1]:
            return False  # family name must match
        if short[0] != long[0]:
            return False  # given name must match
        # Remaining tokens must appear in order in the longer name.
        cursor = 0
        for token in short:
            while cursor < len(long) and long[cursor] != token:
                cursor += 1
            if cursor == len(long):
                return False
            cursor += 1
        return True
