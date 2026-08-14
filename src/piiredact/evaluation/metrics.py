"""Metric computation.

Nothing here is hand-written into a report. Every number in
``EVALUATION_REPORT.md`` is produced by this module from ground truth and a
prediction dump, and can be regenerated with one command.

Metrics reported, and why each one is present:

precision / recall / F1, per type and micro/macro
    The assignment's stated criteria. Per-type because an aggregate hides the
    category that is broken; micro because it weights by occurrence (what a
    compliance officer cares about); macro because it weights categories
    equally (what tells you a rare category is failing).

accuracy
    Explicitly requested by the assignment. Defined as token-level
    classification accuracy - see ``matcher.token_labels`` for why, and for the
    caveat that it is dominated by the non-PII class.

character leak rate
    Ground-truth PII characters left unredacted, over total ground-truth PII
    characters. The compliance metric: the business question is how much
    identifying material survived, not how many spans were matched. Target 0.

negative-control false-positive rate
    Fraction of the 553 known non-PII identifiers (CINs, SEBI registrations,
    monetary amounts, share counts, URLs, non-birth dates) that were redacted.
    This is the direct measurement of the assignment's precision criterion -
    "did you avoid redacting things that weren't actually PII" - and it is
    measured against ground truth built by a pattern set the pipeline never
    sees.

entity-level recall
    Distinct entities found at least once, as opposed to occurrence-level
    recall. Both are reported because they answer different questions: entity
    recall asks "did the system ever notice this person"; occurrence recall
    asks "did it catch every mention". A system can score 100% on the first and
    still leak, which is precisely why both appear.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .matcher import MatchResult, Span, character_leak, match, token_labels


@dataclass
class PRF:
    precision: float = 0.0
    recall: float = 0.0
    f1: float = 0.0
    tp: int = 0
    fp: int = 0
    fn: int = 0
    support: int = 0

    @classmethod
    def from_counts(cls, tp: int, fp: int, fn: int) -> PRF:
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if (precision + recall)
            else 0.0
        )
        return cls(
            precision=round(precision, 4),
            recall=round(recall, 4),
            f1=round(f1, 4),
            tp=tp, fp=fp, fn=fn, support=tp + fn,
        )


@dataclass
class EvaluationReport:
    split: str
    match_mode: str
    per_type: dict[str, PRF] = field(default_factory=dict)
    micro: PRF = field(default_factory=PRF)
    macro: PRF = field(default_factory=PRF)
    accuracy: float = 0.0
    character_leak_rate: float = 0.0
    leaked_characters: int = 0
    total_pii_characters: int = 0
    negative_control_fpr: float = 0.0
    negative_control_violations: list[dict] = field(default_factory=list)
    entity_recall: dict[str, float] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    false_positive_samples: list[dict] = field(default_factory=list)
    false_negative_samples: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["per_type"] = {k: asdict(v) for k, v in self.per_type.items()}
        payload["micro"] = asdict(self.micro)
        payload["macro"] = asdict(self.macro)
        return payload


def evaluate(
    gold: list[Span],
    predicted: list[Span],
    segment_text: dict[str, str],
    negatives: list[Span] | None = None,
    split: str = "all",
    match_mode: str = "relaxed",
    sample_size: int = 15,
) -> EvaluationReport:
    report = EvaluationReport(split=split, match_mode=match_mode)

    types = sorted({s.type for s in gold} | {s.type for s in predicted})
    total_tp = total_fp = total_fn = 0
    macro_parts: list[PRF] = []

    for pii_type in types:
        gold_t = [s for s in gold if s.type == pii_type]
        pred_t = [s for s in predicted if s.type == pii_type]
        result: MatchResult = match(gold_t, pred_t, mode=match_mode)
        prf = PRF.from_counts(result.tp, result.fp, result.fn)
        report.per_type[pii_type] = prf
        total_tp += result.tp
        total_fp += result.fp
        total_fn += result.fn
        # Categories with zero ground-truth support contribute nothing to the
        # macro average - averaging in a 0.0 for a category the document does
        # not contain would understate the system for no reason. Their
        # precision is measured instead by the negative-control FPR and by the
        # per-type max_false_positives gates.
        if prf.support > 0:
            macro_parts.append(prf)

        if result.false_positives:
            report.false_positive_samples.extend(
                {"type": pii_type, "text": s.text[:70], "segment": s.segment_id}
                for s in result.false_positives[:sample_size]
            )
        if result.false_negatives:
            report.false_negative_samples.extend(
                {"type": pii_type, "text": s.text[:70], "segment": s.segment_id}
                for s in result.false_negatives[:sample_size]
            )

    report.micro = PRF.from_counts(total_tp, total_fp, total_fn)
    if macro_parts:
        report.macro = PRF(
            precision=round(sum(p.precision for p in macro_parts) / len(macro_parts), 4),
            recall=round(sum(p.recall for p in macro_parts) / len(macro_parts), 4),
            f1=round(sum(p.f1 for p in macro_parts) / len(macro_parts), 4),
            tp=total_tp, fp=total_fp, fn=total_fn, support=total_tp + total_fn,
        )

    # --- accuracy (token level) -------------------------------------------
    gold_labels, pred_labels = token_labels(gold, predicted, segment_text)
    if gold_labels:
        correct = sum(1 for g, p in zip(gold_labels, pred_labels, strict=False) if g == p)
        report.accuracy = round(correct / len(gold_labels), 4)

    # --- character leak ----------------------------------------------------
    leaked, total_chars = character_leak(gold, predicted)
    report.leaked_characters = leaked
    report.total_pii_characters = total_chars
    report.character_leak_rate = round(leaked / total_chars, 6) if total_chars else 0.0

    # --- negative controls -------------------------------------------------
    if negatives:
        violations = _negative_violations(negatives, predicted)
        report.negative_control_fpr = round(len(violations) / len(negatives), 6)
        report.negative_control_violations = violations[:25]

    # --- entity-level recall ----------------------------------------------
    report.entity_recall = _entity_recall(gold, predicted)

    report.counts = {
        "gold_spans": len(gold),
        "predicted_spans": len(predicted),
        "negative_controls": len(negatives) if negatives else 0,
    }
    return report


def _negative_violations(negatives: list[Span], predicted: list[Span]) -> list[dict]:
    """A negative control is violated when a prediction overlaps it substantially.

    "Substantially" means the prediction covers at least half the control's
    characters. A long ADDRESS span that legitimately contains a PIN code is
    not counted as having redacted the PIN code as a standalone identifier,
    which would be a spurious violation.
    """
    by_segment: dict[str, list[Span]] = {}
    for span in predicted:
        by_segment.setdefault(span.segment_id, []).append(span)

    violations: list[dict] = []
    for control in negatives:
        for pred in by_segment.get(control.segment_id, []):
            overlap = control.overlap_chars(pred)
            if overlap * 2 >= control.length:
                violations.append({
                    "rule": control.type,
                    "text": control.text[:60],
                    "redacted_as": pred.type,
                    "segment": control.segment_id,
                })
                break
    return violations


def _entity_recall(gold: list[Span], predicted: list[Span]) -> dict[str, float]:
    """Distinct ground-truth values found at least once, by type."""
    import re

    def key(span: Span) -> str:
        return re.sub(r"[^a-z0-9]+", " ", span.text.lower()).strip()

    found: dict[str, set[str]] = {}
    for span in predicted:
        found.setdefault(span.type, set()).add(key(span))

    out: dict[str, float] = {}
    gold_by_type: dict[str, set[str]] = {}
    for span in gold:
        gold_by_type.setdefault(span.type, set()).add(key(span))

    for pii_type, values in gold_by_type.items():
        hits = sum(1 for v in values if v in found.get(pii_type, set()))
        out[pii_type] = round(hits / len(values), 4) if values else 0.0
    return out
