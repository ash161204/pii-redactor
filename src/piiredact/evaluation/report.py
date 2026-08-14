"""Markdown rendering of evaluation results.

Every table in ``EVALUATION_REPORT.md`` is produced by this module. Nothing is
typed by hand, which is the point: a metric written into a document by a human
is a claim, a metric rendered from a measurement is evidence, and the two are
indistinguishable to a reader unless the pipeline that produced them is
reproducible.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .harness import GateViolation
from .metrics import EvaluationReport


def render_report(
    report: EvaluationReport,
    violations: list[GateViolation],
    document_name: str,
) -> str:
    lines: list[str] = []
    add = lines.append

    add(f"# Evaluation results — `{document_name}`")
    add("")
    add(f"- Split: **{report.split}**")
    add(f"- Matching: **{report.match_mode}**"
        + (" (same type, IoU ≥ 0.5)" if report.match_mode == "relaxed"
           else " (exact offsets and type)"))
    add(f"- Ground-truth spans: {report.counts['gold_spans']:,}")
    add(f"- Predicted spans: {report.counts['predicted_spans']:,}")
    add(f"- Negative controls: {report.counts['negative_controls']:,}")
    add(f"- Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    add("")

    add("## Headline metrics")
    add("")
    add("| Metric | Value |")
    add("|---|---:|")
    add(f"| Precision (micro) | {report.micro.precision:.4f} |")
    add(f"| Recall (micro) | {report.micro.recall:.4f} |")
    add(f"| F1 (micro) | {report.micro.f1:.4f} |")
    add(f"| Precision (macro) | {report.macro.precision:.4f} |")
    add(f"| Recall (macro) | {report.macro.recall:.4f} |")
    add(f"| F1 (macro) | {report.macro.f1:.4f} |")
    add(f"| Accuracy (token-level) | {report.accuracy:.4f} |")
    add(f"| Character leak rate | {report.character_leak_rate:.4f} |")
    add(f"| Negative-control FPR | {report.negative_control_fpr:.4f} |")
    add("")

    add("## Per category")
    add("")
    add("| Category | Precision | Recall | F1 | TP | FP | FN | Support |")
    add("|---|---:|---:|---:|---:|---:|---:|---:|")
    for pii_type, prf in sorted(report.per_type.items()):
        add(f"| {pii_type} | {prf.precision:.3f} | {prf.recall:.3f} | {prf.f1:.3f} "
            f"| {prf.tp} | {prf.fp} | {prf.fn} | {prf.support} |")
    add("")

    if report.entity_recall:
        add("## Entity-level recall")
        add("")
        add("Distinct ground-truth values found at least once, as opposed to "
            "occurrence-level recall above. Both are reported because they "
            "answer different questions: did the system ever notice this "
            "person, versus did it catch every mention of them.")
        add("")
        add("| Category | Entity recall |")
        add("|---|---:|")
        for pii_type, value in sorted(report.entity_recall.items()):
            add(f"| {pii_type} | {value:.3f} |")
        add("")

    add("## Quality gates")
    add("")
    if violations:
        add("| Gate | Expected | Actual |")
        add("|---|---:|---:|")
        for violation in violations:
            add(f"| {violation.gate} | {violation.expected} | {violation.actual} |")
    else:
        add("All gates in `configs/quality_gates.yaml` passed.")
    add("")

    if report.negative_control_violations:
        add("## Negative-control violations")
        add("")
        add("Known non-PII identifiers that were redacted. Each one is a "
            "precision failure against the assignment's explicit criterion.")
        add("")
        add("| Rule | Value | Redacted as |")
        add("|---|---|---|")
        for violation in report.negative_control_violations[:20]:
            add(f"| {violation['rule']} | `{violation['text']}` "
                f"| {violation['redacted_as']} |")
        add("")

    if report.false_positive_samples:
        add("## False-positive samples")
        add("")
        add("| Category | Value |")
        add("|---|---|")
        for sample in report.false_positive_samples[:25]:
            add(f"| {sample['type']} | `{sample['text']}` |")
        add("")

    if report.false_negative_samples:
        add("## False-negative samples")
        add("")
        add("| Category | Missed value |")
        add("|---|---|")
        for sample in report.false_negative_samples[:25]:
            add(f"| {sample['type']} | `{sample['text']}` |")
        add("")

    return "\n".join(lines)


def render_ablation(rows: list[dict[str, Any]], document_name: str) -> str:
    lines: list[str] = []
    add = lines.append

    add(f"# Ablation study — `{document_name}`")
    add("")
    add("Each stage is cumulative: it enables everything the stage above "
        "enabled, plus one more component. The **delta between consecutive "
        "rows is that component's measured contribution**. A component that "
        "does not move these numbers has no business being in the codebase.")
    add("")
    add("| Stage | Precision | Recall | F1 | Accuracy | Leak | Neg-FPR | TP | FP | FN |")
    add("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for row in rows:
        add(f"| {row['stage']} | {row['precision']:.3f} | {row['recall']:.3f} "
            f"| {row['f1']:.3f} | {row['accuracy']:.3f} | {row['leak_rate']:.3f} "
            f"| {row['neg_fpr']:.4f} | {row['tp']} | {row['fp']} | {row['fn']} |")
    add("")

    add("## Per-category F1 by stage")
    add("")
    types = sorted({t for row in rows for t in row["per_type"]})
    add("| Stage | " + " | ".join(types) + " |")
    add("|---" * (len(types) + 1) + "|")
    for row in rows:
        cells = [f"{row['per_type'].get(t, 0.0):.3f}" for t in types]
        add(f"| {row['stage']} | " + " | ".join(cells) + " |")
    add("")

    if len(rows) >= 2:
        first, last = rows[0], rows[-1]
        add("## Summary")
        add("")
        add(f"Moving from the regex-only baseline to the full system changes "
            f"precision {first['precision']:.3f} → {last['precision']:.3f}, "
            f"recall {first['recall']:.3f} → {last['recall']:.3f}, and "
            f"F1 {first['f1']:.3f} → {last['f1']:.3f}.")
        add("")

    return "\n".join(lines)
