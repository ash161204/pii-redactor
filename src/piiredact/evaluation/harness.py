"""Evaluation harness: runs the system, scores it, and enforces quality gates.

Separation of concerns
----------------------
This module imports the pipeline in order to *run* it, and imports the metrics
in order to *score* it, but the scoring path shares no logic with the detection
path. The harness never asks a detector how confident it was, never consults
the glossary, and never sees a resolution decision. It compares two span lists
and a document. That is what makes it a judge rather than a self-report.

Quality gates
-------------
``configs/quality_gates.yaml`` declares minimum acceptable metrics. ``run()``
returns a non-zero exit code when any gate is breached, so the same command
serves as a local check and as a CI regression barrier. Without a gate, an
evaluation suite is decoration - it tells you a number changed but nothing
stops the change landing.

Ablation
--------
``ablate()`` re-runs the whole evaluation with detector subsets enabled, which
produces the iteration table in ``EVALUATION_REPORT.md``. This is the only
honest way to claim that a component earns its place: the numbers are measured,
not asserted, and a component that does not move them should be deleted.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ..config import Settings, load_settings
from ..detection.base import DetectorRegistry
from ..ingestion.base import get_adapter
from ..logging_setup import get_logger
from ..models import Document
from ..resolution import NegativeControlGate, SpanMerger
from .matcher import Span
from .metrics import EvaluationReport, evaluate

log = get_logger("evaluation")


@dataclass
class GateViolation:
    gate: str
    expected: float
    actual: float
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.gate}: expected {self.expected}, got {self.actual} {self.detail}".strip()


def load_ground_truth(path: Path) -> tuple[list[Span], dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    spans = [
        Span(
            segment_id=s["segment_id"], start=s["start"], end=s["end"],
            type=s["type"], text=s["text"], split=s.get("split", "dev"),
        )
        for s in payload["spans"]
    ]
    return spans, payload


def load_negatives(path: Path) -> list[Span]:
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [
        Span(
            segment_id=s["segment_id"], start=s["start"], end=s["end"],
            type=s["rule"], text=s["text"], split=s.get("split", "dev"),
        )
        for s in payload["negatives"]
    ]


def predict(document: Document, settings: Settings, repo_root: Path) -> list[Span]:
    """Run detection + resolution and return accepted spans.

    Deliberately stops before pseudonymisation and writing: the metrics measure
    *detection* quality. Output-artifact quality is measured separately by the
    verification checks, which run against the written document.
    """
    gate = NegativeControlGate(settings, repo_root)
    gate.load_glossary(document)
    registry = DetectorRegistry(settings)

    candidates = []
    for segment in document.segments:
        for detector in registry.first_pass:
            try:
                candidates.extend(detector.detect(segment))
            except Exception as exc:
                log.error("detector_failed", extra={
                    "detector": detector.name, "error": str(exc)})

    segment_text = {s.id: s.text for s in document.segments}
    gate.apply(candidates, segment_text)
    accepted = SpanMerger(settings).resolve(candidates)

    # Second pass, mirroring the pipeline so evaluation measures what ships.
    if registry.second_pass:
        from ..detection.alias import AliasExpansionDetector
        from ..resolution import EntityLinker

        entities, _ = EntityLinker().link(accepted)
        alias_table = AliasExpansionDetector.build_alias_table(
            entities, "\n".join(segment_text.values()), settings
        )
        if alias_table:
            extra = []
            for segment in document.segments:
                for detector in registry.second_pass:
                    extra.extend(detector.detect_with_context(segment, {"aliases": alias_table}))
            if extra:
                for candidate in candidates:
                    candidate.decision = None
                    candidate.decision_reason = ""
                combined = candidates + extra
                gate.apply(combined, segment_text)
                accepted = SpanMerger(settings).resolve(combined)

    return [
        Span(segment_id=c.segment_id, start=c.start, end=c.end,
             type=c.type.value, text=c.text)
        for c in accepted
    ]


def run(
    document_path: Path,
    repo_root: Path,
    gt_path: Path | None = None,
    negatives_path: Path | None = None,
    split: str = "all",
    match_mode: str = "relaxed",
    settings: Settings | None = None,
    enforce_gates: bool = True,
) -> tuple[EvaluationReport, list[GateViolation]]:
    settings = settings or load_settings()
    gt_path = gt_path or repo_root / "evals" / "ground_truth" / "gt_v1.json"
    negatives_path = negatives_path or repo_root / "evals" / "ground_truth" / "negatives_v1.json"

    document = get_adapter(document_path).read(document_path)
    segment_text = {s.id: s.text for s in document.segments}

    gold_all, meta = load_ground_truth(gt_path)
    if meta.get("source_document") != document_path.name:
        log.warning("ground_truth_document_mismatch", extra={
            "ground_truth_for": meta.get("source_document"),
            "evaluating": document_path.name,
            "impact": "metrics may be meaningless; rebuild ground truth",
        })

    gold = gold_all if split == "all" else [s for s in gold_all if s.split == split]
    negatives_all = load_negatives(negatives_path)
    negatives = (
        negatives_all if split == "all"
        else [s for s in negatives_all if s.split == split]
    )

    predicted = predict(document, settings, repo_root)
    # Restrict predictions to the segments ground truth actually covers, so a
    # prediction in an unannotated region is not counted as a false positive.
    # Negative controls span the whole document and are scored separately, so
    # precision on red herrings is still measured everywhere.
    annotated = {s.segment_id for s in gold}
    scoped = [p for p in predicted if p.segment_id in annotated]

    report = evaluate(
        gold=gold, predicted=scoped, segment_text=segment_text,
        negatives=negatives, split=split, match_mode=match_mode,
    )
    # Negative-control FPR is measured against *all* predictions, document-wide.
    from .metrics import _negative_violations

    if negatives:
        violations = _negative_violations(negatives, predicted)
        report.negative_control_fpr = round(len(violations) / len(negatives), 6)
        report.negative_control_violations = violations[:25]

    violations_list = check_gates(report, repo_root) if enforce_gates else []
    return report, violations_list


def check_gates(report: EvaluationReport, repo_root: Path) -> list[GateViolation]:
    path = repo_root / "configs" / "quality_gates.yaml"
    if not path.exists():
        return []
    gates = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    violations: list[GateViolation] = []

    overall = gates.get("overall", {})
    checks = (
        ("micro_precision_min", report.micro.precision, "min"),
        ("micro_recall_min", report.micro.recall, "min"),
        ("micro_f1_min", report.micro.f1, "min"),
        ("character_leak_rate_max", report.character_leak_rate, "max"),
        ("negative_control_fpr_max", report.negative_control_fpr, "max"),
    )
    for name, actual, direction in checks:
        if name not in overall:
            continue
        expected = float(overall[name])
        if direction == "min" and actual < expected:
            violations.append(GateViolation(name, expected, actual))
        elif direction == "max" and actual > expected:
            violations.append(GateViolation(name, expected, actual))

    # A precision/recall gate on a handful of examples measures sampling noise,
    # not quality: one span either way swings the number by 0.1. Below this
    # support the ratio gates are skipped and only the absolute
    # max_false_positives gate applies, which is meaningful at any support.
    min_support = int(overall.get("per_type_min_support", 20))

    for pii_type, rules in (gates.get("per_type") or {}).items():
        prf = report.per_type.get(pii_type)
        if prf is None:
            continue
        gate_ratios = prf.support >= min_support
        if gate_ratios and "precision_min" in rules and prf.precision < rules["precision_min"]:
            violations.append(GateViolation(
                f"{pii_type}.precision", float(rules["precision_min"]), prf.precision))
        if gate_ratios and "recall_min" in rules and prf.recall < rules["recall_min"]:
            violations.append(GateViolation(
                f"{pii_type}.recall", float(rules["recall_min"]), prf.recall))
        if "max_false_positives" in rules and prf.fp > rules["max_false_positives"]:
            violations.append(GateViolation(
                f"{pii_type}.false_positives", float(rules["max_false_positives"]),
                float(prf.fp),
                detail="(category has zero instances in this corpus)"))
    return violations


# ---------------------------------------------------------------------------
#: Cumulative ablation. Each stage adds capability to the one above, so the
#: delta between consecutive rows is that component's measured contribution.
ABLATION_STAGES: tuple[tuple[str, dict[str, Any]], ...] = (
    ("1. regex only (typical baseline)", {
        "detectors": {
            "email": True, "phone": True, "ssn": True, "credit_card": True,
            "ip_address": True, "dob": True, "national_id": False,
            "person_ner": False, "org_ner": False, "company_suffix": False,
            "address": False, "context_anchored": False, "alias_expansion": False,
        },
    }),
    ("2. + spaCy NER (person/org)", {
        "detectors": {
            "email": True, "phone": True, "ssn": True, "credit_card": True,
            "ip_address": True, "dob": True, "national_id": False,
            "person_ner": True, "org_ner": True, "company_suffix": False,
            "address": False, "context_anchored": False, "alias_expansion": False,
        },
    }),
    ("3. + deterministic company & address", {
        "detectors": {
            "email": True, "phone": True, "ssn": True, "credit_card": True,
            "ip_address": True, "dob": True, "national_id": True,
            "person_ner": True, "org_ner": True, "company_suffix": True,
            "address": True, "context_anchored": False, "alias_expansion": False,
        },
    }),
    ("4. + context-anchored (structural)", {
        "detectors": {
            "email": True, "phone": True, "ssn": True, "credit_card": True,
            "ip_address": True, "dob": True, "national_id": True,
            "person_ner": True, "org_ner": True, "company_suffix": True,
            "address": True, "context_anchored": True, "alias_expansion": False,
        },
    }),
    ("5. + alias expansion (full system)", {}),
)


def ablate(
    document_path: Path,
    repo_root: Path,
    split: str = "all",
    match_mode: str = "relaxed",
) -> list[dict[str, Any]]:
    """Measure each architectural layer's contribution."""
    rows: list[dict[str, Any]] = []
    for label, overrides in ABLATION_STAGES:
        settings = load_settings(overrides=overrides)
        report, _ = run(
            document_path, repo_root, split=split, match_mode=match_mode,
            settings=settings, enforce_gates=False,
        )
        rows.append({
            "stage": label,
            "precision": report.micro.precision,
            "recall": report.micro.recall,
            "f1": report.micro.f1,
            "accuracy": report.accuracy,
            "leak_rate": report.character_leak_rate,
            "neg_fpr": report.negative_control_fpr,
            "tp": report.micro.tp, "fp": report.micro.fp, "fn": report.micro.fn,
            "per_type": {k: v.f1 for k, v in report.per_type.items()},
        })
        log.info("ablation_stage_complete", extra={
            "stage": label, "f1": report.micro.f1, "recall": report.micro.recall})
    return rows
