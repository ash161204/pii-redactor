"""Conflict resolution over overlapping candidate spans.

Why a separate stage exists
---------------------------
Independent detectors will disagree, and on this document they disagree
constantly:

*   ``Sarthak.malvadkar@kshinterantional.com`` - the EMAIL detector claims the
    whole string at 0.99; the PERSON detector may claim ``Sarthak`` inside it;
    the bare-domain rule sees ``kshinterantional.com``.
*   ``Nuvama Wealth Management Limited`` - the deterministic suffix rule claims
    all four tokens at 0.94; spaCy ORG claims just ``Nuvama`` at 0.62.
*   ``12 Buena Monte, NCL co-operative housing society, Panchvati, Pashan,
    Pune - 411 008, Maharashtra, India`` - ADDRESS claims the whole span;
    PERSON may claim ``Buena Monte``; the DIN detector eyes ``411 008``.

The sequential alternative - each detector replacing text as it goes - produces
nested and interleaved replacements, corrupt output, and no way to explain what
happened. Resolving *before* mutating anything is what makes the output
explainable and the audit trail meaningful.

Resolution policy
-----------------
Candidates are grouped into connected components of mutually-overlapping spans
(a simple interval graph). Within each component, a winner is selected by, in
order:

1.  **Containment preference** - a span that strictly contains another is
    preferred, because redacting the whole address is strictly safer than
    redacting a fragment of it. Recall-safety beats span minimality here: a
    partially redacted address still re-identifies.
2.  **Detector priority** - structurally validated detectors (Luhn,
    libphonenumber, ipaddress, RFC-shaped email) outrank statistical ones. A
    checksum is stronger evidence than a model score.
3.  **Confidence**.
4.  **Length**, then **start offset**, for a total order. Determinism matters:
    the same input must produce the same output on every run and every machine,
    or the evaluation is not reproducible.

Losers are retained with ``REJECTED_OVERLAP`` and the winner recorded, so the
audit trail shows the reasoning rather than silently discarding work.
"""

from __future__ import annotations

from collections import defaultdict

from ..config import Settings
from ..logging_setup import get_logger
from ..models import DETERMINISTIC_TYPES, Candidate, Decision

log = get_logger("resolution.merger")


class SpanMerger:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def resolve(self, candidates: list[Candidate]) -> list[Candidate]:
        """Return the accepted, non-overlapping candidate set.

        Input candidates are mutated in place with their decisions so the
        caller can also inspect the rejects.
        """
        alive = [c for c in candidates if c.decision is None]

        # Threshold and type gating first - cheaper than graph work.
        survivors: list[Candidate] = []
        for candidate in alive:
            if not self.settings.type_enabled(candidate.type):
                candidate.decision = Decision.REJECTED_TYPE_DISABLED
                candidate.decision_reason = f"{candidate.type.value} disabled in config"
                continue
            if candidate.confidence < self.settings.thresholds.confidence_min:
                candidate.decision = Decision.REJECTED_LOW_CONFIDENCE
                candidate.decision_reason = (
                    f"confidence {candidate.confidence:.2f} < "
                    f"{self.settings.thresholds.confidence_min:.2f}"
                )
                continue
            survivors.append(candidate)

        accepted: list[Candidate] = []
        by_segment: dict[str, list[Candidate]] = defaultdict(list)
        for candidate in survivors:
            by_segment[candidate.segment_id].append(candidate)

        for _segment_id, group in by_segment.items():
            group.sort(key=lambda c: (c.start, -c.end))
            accepted.extend(self._resolve_segment(group))

        log.info("spans_resolved", extra={
            "proposed": len(candidates),
            "accepted": len(accepted),
            "rejected_overlap": sum(
                1 for c in candidates if c.decision is Decision.REJECTED_OVERLAP),
        })
        return accepted

    # ------------------------------------------------------------------
    def _resolve_segment(self, group: list[Candidate]) -> list[Candidate]:
        accepted: list[Candidate] = []
        index = 0
        while index < len(group):
            # Build one connected component of overlapping spans.
            component = [group[index]]
            reach = group[index].end
            cursor = index + 1
            while cursor < len(group) and group[cursor].start < reach:
                component.append(group[cursor])
                reach = max(reach, group[cursor].end)
                cursor += 1
            index = cursor
            accepted.extend(self._select(component))
        return accepted

    def _select(self, component: list[Candidate]) -> list[Candidate]:
        if len(component) == 1:
            component[0].decision = Decision.ACCEPTED
            component[0].decision_reason = "no conflict"
            return component

        chosen: list[Candidate] = []
        remaining = sorted(component, key=self._rank)
        while remaining:
            winner = remaining.pop(0)
            winner.decision = Decision.ACCEPTED
            winner.decision_reason = (
                f"won overlap vs {len(remaining)} candidate(s) "
                f"[{winner.detector}, conf={winner.confidence:.2f}]"
            )
            chosen.append(winner)
            still: list[Candidate] = []
            for other in remaining:
                if other.overlaps(winner):
                    other.decision = Decision.REJECTED_OVERLAP
                    other.decision_reason = (
                        f"overlapped by {winner.detector}/{winner.type.value} "
                        f"(conf {winner.confidence:.2f} vs {other.confidence:.2f})"
                    )
                else:
                    still.append(other)
            remaining = still
        return chosen

    @staticmethod
    def _rank(candidate: Candidate) -> tuple:
        """Sort key: lower tuple sorts first, i.e. wins.

        Deterministic total order - no ties left to dict/set iteration order.
        """
        deterministic = 0 if candidate.type in DETERMINISTIC_TYPES else 1
        return (
            deterministic,
            -candidate.length,          # containment / longest-span preference
            -candidate.confidence,
            candidate.start,
            candidate.detector,
        )
