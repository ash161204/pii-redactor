"""Matching predicted spans against ground truth.

Two matching regimes are reported, always both, because reporting only one is
how evaluation numbers become misleading.

``strict``
    Exact offsets and exact type. Unforgiving, and the honest headline for a
    system whose job is to replace precise character ranges.

``relaxed``
    Same type, and Intersection-over-Union >= 0.5. This is the regime that
    matters operationally for long spans: an ADDRESS prediction that captures
    95% of a ground-truth address has, in privacy terms, done its job, and
    scoring it as both a false positive *and* a false negative (as strict
    matching does) double-punishes a near-miss and obscures whether the
    detector found the address at all.

The rule followed here, and stated in the report: **tune against relaxed,
publish strict alongside it.** Optimising against strict offsets encourages
overfitting span boundaries to one document; publishing only relaxed flatters
the result.

Matching is greedy over descending IoU with one-to-one assignment, so a single
prediction can never satisfy two ground-truth spans (which would inflate
recall) and a single ground-truth span can never absolve two predictions
(which would inflate precision).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Span:
    segment_id: str
    start: int
    end: int
    type: str
    text: str = ""
    split: str = "dev"

    @property
    def length(self) -> int:
        return self.end - self.start

    def iou(self, other: "Span") -> float:
        if self.segment_id != other.segment_id:
            return 0.0
        overlap = min(self.end, other.end) - max(self.start, other.start)
        if overlap <= 0:
            return 0.0
        union = max(self.end, other.end) - min(self.start, other.start)
        return overlap / union if union else 0.0

    def overlap_chars(self, other: "Span") -> int:
        if self.segment_id != other.segment_id:
            return 0
        return max(0, min(self.end, other.end) - max(self.start, other.start))


@dataclass
class MatchResult:
    true_positives: list[tuple[Span, Span]] = field(default_factory=list)
    false_positives: list[Span] = field(default_factory=list)
    false_negatives: list[Span] = field(default_factory=list)

    @property
    def tp(self) -> int:
        return len(self.true_positives)

    @property
    def fp(self) -> int:
        return len(self.false_positives)

    @property
    def fn(self) -> int:
        return len(self.false_negatives)


def match(
    gold: list[Span],
    predicted: list[Span],
    mode: str = "relaxed",
    iou_threshold: float = 0.5,
) -> MatchResult:
    """One-to-one greedy assignment between gold and predicted spans."""
    if mode not in ("strict", "relaxed"):
        raise ValueError(f"unknown match mode: {mode}")

    # Index by segment so we never compare spans that cannot overlap.
    by_segment: dict[str, list[Span]] = {}
    for span in predicted:
        by_segment.setdefault(span.segment_id, []).append(span)

    pairs: list[tuple[float, Span, Span]] = []
    for gold_span in gold:
        for pred_span in by_segment.get(gold_span.segment_id, []):
            if pred_span.type != gold_span.type:
                continue
            if mode == "strict":
                if pred_span.start == gold_span.start and pred_span.end == gold_span.end:
                    pairs.append((1.0, gold_span, pred_span))
            else:
                score = gold_span.iou(pred_span)
                if score >= iou_threshold:
                    pairs.append((score, gold_span, pred_span))

    # Descending IoU, then a deterministic tiebreak so results are reproducible.
    pairs.sort(key=lambda p: (-p[0], p[1].segment_id, p[1].start, p[2].start))

    used_gold: set[int] = set()
    used_pred: set[int] = set()
    result = MatchResult()
    for _score, gold_span, pred_span in pairs:
        gid, pid = id(gold_span), id(pred_span)
        if gid in used_gold or pid in used_pred:
            continue
        used_gold.add(gid)
        used_pred.add(pid)
        result.true_positives.append((gold_span, pred_span))

    result.false_negatives = [g for g in gold if id(g) not in used_gold]
    result.false_positives = [p for p in predicted if id(p) not in used_pred]
    return result


def character_leak(gold: list[Span], predicted: list[Span]) -> tuple[int, int]:
    """Ground-truth PII characters left uncovered by any prediction.

    Returns ``(leaked_chars, total_gold_chars)``.

    This is the metric that answers the actual compliance question. Span-level
    recall says "did you find the entity"; character leak says "how much
    identifying material survived". A detector that finds an address but clips
    the house number scores a relaxed true positive and still leaks the house
    number - only this metric shows it.

    Type-agnostic on purpose: a character covered by a *differently typed*
    prediction is still redacted, and therefore not leaked. Mistyping is a
    quality problem, measured by per-type precision; it is not a privacy breach.
    """
    by_segment: dict[str, list[Span]] = {}
    for span in predicted:
        by_segment.setdefault(span.segment_id, []).append(span)

    leaked = 0
    total = 0
    for gold_span in gold:
        total += gold_span.length
        covered = bytearray(gold_span.length)
        for pred_span in by_segment.get(gold_span.segment_id, []):
            lo = max(gold_span.start, pred_span.start)
            hi = min(gold_span.end, pred_span.end)
            for i in range(lo - gold_span.start, hi - gold_span.start):
                covered[i] = 1
        leaked += covered.count(0)
    return leaked, total


def token_labels(
    gold: list[Span], predicted: list[Span], segment_text: dict[str, str]
) -> tuple[list[str], list[str]]:
    """Per-token gold and predicted labels, for the accuracy metric.

    The assignment asks explicitly for *accuracy* alongside precision and
    recall. Span-level accuracy is ill-defined (there is no natural "true
    negative span"), so accuracy is defined here as **token-level
    classification accuracy**: every whitespace-delimited token in an annotated
    segment carries either a PII type or ``O``, and accuracy is the fraction
    labelled correctly.

    This definition is stated in EVALUATION_REPORT.md rather than left implicit,
    because token accuracy is dominated by the ``O`` class - well over 95% of
    tokens are not PII - and will always look high. It is reported for
    completeness and because it was asked for; precision, recall and the
    character leak rate are the metrics that actually discriminate.
    """
    gold_labels: list[str] = []
    pred_labels: list[str] = []

    gold_by_seg: dict[str, list[Span]] = {}
    pred_by_seg: dict[str, list[Span]] = {}
    for span in gold:
        gold_by_seg.setdefault(span.segment_id, []).append(span)
    for span in predicted:
        pred_by_seg.setdefault(span.segment_id, []).append(span)

    for segment_id in sorted(gold_by_seg):
        text = segment_text.get(segment_id, "")
        for match_obj in _tokenize(text):
            start, end = match_obj
            gold_labels.append(_label_at(start, end, gold_by_seg.get(segment_id, [])))
            pred_labels.append(_label_at(start, end, pred_by_seg.get(segment_id, [])))
    return gold_labels, pred_labels


def _tokenize(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start = None
    for index, char in enumerate(text):
        if char.isspace():
            if start is not None:
                spans.append((start, index))
                start = None
        elif start is None:
            start = index
    if start is not None:
        spans.append((start, len(text)))
    return spans


def _label_at(start: int, end: int, spans: list[Span]) -> str:
    """A token belongs to a span if the majority of its characters are inside."""
    best_type = "O"
    best_overlap = 0
    for span in spans:
        overlap = max(0, min(end, span.end) - max(start, span.start))
        if overlap > best_overlap:
            best_overlap = overlap
            best_type = span.type
    return best_type if best_overlap * 2 >= (end - start) else "O"
