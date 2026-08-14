#!/usr/bin/env python3
"""Build span-level ground truth by projecting a curated lexicon.

Why not annotate by hand from a blank page
------------------------------------------
The document is ~369,000 characters. Exhaustive manual span annotation is not
feasible in the assignment's time budget, and - more importantly - it is not
how production NLP teams build ground truth. Humans are unreliable at *finding*
and reliable at *judging*, so the standard technique is pre-annotation followed
by adjudication.

This script implements the projection half. The human half already happened:
``lexicon_v1.json`` is a curated inventory of the distinct PII values in the
document, assembled by reading it and by label-anchored extraction (values
after "Contact Person:", the DIN column of the board table, and so on).

Independence from the system under test
---------------------------------------
This is the property that makes the resulting metrics meaningful. The builder
imports **no detector, no confidence model, no glossary harvester and no span
merger**. It uses exact, longest-first string matching and nothing else. The
only code shared with the pipeline is ``canonicalize`` - which they *must*
share, because ground truth and predictions have to live in the same coordinate
system or the matcher silently misaligns and reports optimistic nonsense.

Dev / test split
----------------
Segments are assigned to ``dev`` or ``test`` by a hash of their id, 70/30. The
split is deterministic and content-addressed, so it is stable across runs and
cannot be gamed by reordering. Detector thresholds are tuned against ``dev``
only; ``test`` numbers are reported once. This is the difference between "my
system scores 0.94" and "my system scores 0.94 on data I did not tune on".

Known limitation, stated rather than hidden
-------------------------------------------
Dictionary projection can only find surface forms present in the lexicon. Its
own recall is therefore bounded by lexicon completeness. Two mitigations:

1.  ``--audit`` reports pipeline detections that ground truth does not contain,
    so a human can adjudicate genuine misses into the lexicon. Corrections are
    logged in ``evals/ground_truth/CHANGELOG.md`` rather than silently applied,
    so the ground truth is never quietly fitted to the pipeline's output.
2.  The negative-control set is built independently and exhaustively by pattern,
    so precision measurement does not depend on lexicon completeness at all.

Usage::

    python scripts/build_ground_truth.py data/input/red_herring_prospectus.md
    python scripts/build_ground_truth.py <doc> --audit
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from piiredact.ingestion.base import canonicalize, get_adapter  # noqa: E402

GT_DIR = REPO_ROOT / "evals" / "ground_truth"

#: Patterns for the negative-control set. Built exhaustively and independently
#: of both the lexicon and the pipeline, so precision on red herrings is
#: measured against ground truth that no part of the system helped construct.
NEGATIVE_PATTERNS: dict[str, str] = {
    "corporate_identity_number": r"\b[UL]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b",
    "sebi_registration_number": r"\bIN[A-Z]{1,2}\d{8,9}\b",
    "audit_firm_registration": r"\b\d{6}[A-Z](?:/\s?[A-Z]?\d{6})?\b",
    "membership_number": r"\b[MA]-\d{5,7}\b",
    "monetary_amount": r"₹\s?[\d,]+(?:\.\d+)?(?:\s+million)?",
    "share_count": r"(?<![\d.])\d{1,3}(?:,\d{2,3}){2,}(?![\d])",
    "url": r"\b(?:https?://|www\.)[^\s,;)\]]+",
    "non_birth_date": (
        r"\b(?:January|February|March|April|May|June|July|August|September|"
        r"October|November|December)\s+\d{1,2},\s+\d{4}\b"
    ),
    "page_reference": r"\bpage\s+\d{1,4}\b",
}


def split_for(segment_id: str) -> str:
    """Deterministic 70/30 dev/test assignment."""
    digest = hashlib.blake2b(segment_id.encode(), digest_size=4).digest()
    return "dev" if int.from_bytes(digest, "big") % 10 < 7 else "test"


def project(document, lexicon: dict) -> list[dict]:
    """Exact, longest-first, non-overlapping projection of lexicon onto text."""
    entries: list[tuple[str, str]] = []
    for pii_type, values in lexicon.items():
        if pii_type.isupper() and isinstance(values, list):
            # Lexicon values must be pushed through the *same* normaliser the
            # document text went through, or en-dashes, non-breaking spaces and
            # collapsed whitespace cause silent match failures. This bit the
            # first build: 16 of 27 addresses failed to project purely because
            # the lexicon carried U+2013 and the canonical text carries '-'.
            entries.extend((canonicalize(value), pii_type) for value in values)
    entries = [(v, t) for v, t in entries if v]
    # Longest first so "Kushal Subbayya Hegde" wins over "Kushal Hegde", and
    # "KSH International Private Limited" over "KSH International Limited".
    entries.sort(key=lambda pair: -len(pair[0]))

    compiled = [
        (re.compile(rf"(?<![\w@.]){re.escape(value)}(?![\w@.])"), value, pii_type)
        for value, pii_type in entries
    ]

    spans: list[dict] = []
    for segment in document.segments:
        taken: list[tuple[int, int]] = []
        for pattern, _value, pii_type in compiled:
            for match in pattern.finditer(segment.text):
                start, end = match.span()
                if any(s < end and start < e for s, e in taken):
                    continue
                taken.append((start, end))
                spans.append({
                    "segment_id": segment.id,
                    "start": start,
                    "end": end,
                    "text": segment.text[start:end],
                    "type": pii_type,
                    "split": split_for(segment.id),
                })
    spans.sort(key=lambda s: (s["segment_id"], s["start"]))
    return spans


def build_negatives(document) -> list[dict]:
    compiled = {name: re.compile(p) for name, p in NEGATIVE_PATTERNS.items()}
    out: list[dict] = []
    for segment in document.segments:
        for name, pattern in compiled.items():
            for match in pattern.finditer(segment.text):
                out.append({
                    "segment_id": segment.id,
                    "start": match.start(),
                    "end": match.end(),
                    "text": match.group(0),
                    "rule": name,
                    "split": split_for(segment.id),
                })
    return out


def audit(document, spans: list[dict], repo_root: Path) -> None:
    """Report pipeline detections absent from ground truth, for adjudication.

    Deliberately a *report*, not an auto-merge. Silently absorbing every
    detection into ground truth would make the metrics meaningless - the system
    would be grading itself.
    """
    from piiredact.config import load_settings
    from piiredact.detection.base import DetectorRegistry
    from piiredact.resolution import NegativeControlGate, SpanMerger

    settings = load_settings()
    gate = NegativeControlGate(settings, repo_root)
    gate.load_glossary(document)
    registry = DetectorRegistry(settings)

    predictions = []
    for segment in document.segments:
        for detector in registry.first_pass:
            predictions.extend(detector.detect(segment))
    gate.apply(predictions, {s.id: s.text for s in document.segments})
    accepted = SpanMerger(settings).resolve(predictions)

    gt_index = {(s["segment_id"], s["start"], s["end"]) for s in spans}
    gt_values = {s["text"].lower() for s in spans}

    unmatched: dict[str, set[str]] = {}
    for candidate in accepted:
        key = (candidate.segment_id, candidate.start, candidate.end)
        if key in gt_index or candidate.text.lower() in gt_values:
            continue
        unmatched.setdefault(candidate.type.value, set()).add(candidate.text)

    print("\n=== GT GAP AUDIT: detections not present in ground truth ===")
    print("Adjudicate each: a genuine miss belongs in lexicon_v1.json (log it in")
    print("CHANGELOG.md); anything else is a true false positive and stays out.\n")
    for pii_type, values in sorted(unmatched.items()):
        sample = sorted(values)[:25]
        print(f"{pii_type} ({len(values)} distinct):")
        for value in sample:
            print(f"    {value[:90]!r}")
        print()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document", type=Path)
    parser.add_argument("--lexicon", type=Path, default=GT_DIR / "lexicon_v1.json")
    parser.add_argument("--out", type=Path, default=GT_DIR / "gt_v1.json")
    parser.add_argument("--audit", action="store_true",
                        help="report pipeline detections missing from GT")
    args = parser.parse_args()

    document = get_adapter(args.document).read(args.document)
    lexicon = json.loads(args.lexicon.read_text(encoding="utf-8"))

    spans = project(document, lexicon)
    negatives = build_negatives(document)

    source_hash = hashlib.sha256(args.document.read_bytes()).hexdigest()
    by_type: dict[str, int] = {}
    for span in spans:
        by_type[span["type"]] = by_type.get(span["type"], 0) + 1

    payload = {
        "schema_version": "1.0.0",
        "ground_truth_version": "v1",
        "source_document": args.document.name,
        "source_sha256": source_hash,
        "lexicon_version": lexicon.get("lexicon_version"),
        "method": "curated-lexicon projection by exact longest-first matching",
        "split_policy": "blake2b(segment_id) % 10 < 7 -> dev, else test",
        "counts": {
            "total_spans": len(spans),
            "by_type": by_type,
            "dev": sum(1 for s in spans if s["split"] == "dev"),
            "test": sum(1 for s in spans if s["split"] == "test"),
        },
        "spans": spans,
    }
    args.out.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")

    neg_payload = {
        "schema_version": "1.0.0",
        "source_document": args.document.name,
        "source_sha256": source_hash,
        "policy": (
            "Values that identify a corporate entity, a security, a filing or a "
            "document reference. Redacting any of these is a false positive."
        ),
        "counts": {"total": len(negatives)},
        "negatives": negatives,
    }
    (GT_DIR / "negatives_v1.json").write_text(
        json.dumps(neg_payload, indent=1, ensure_ascii=False), encoding="utf-8"
    )

    print(f"ground truth : {len(spans)} spans -> {args.out}")
    print(f"  by type    : {by_type}")
    print(f"  dev/test   : {payload['counts']['dev']}/{payload['counts']['test']}")
    print(f"negatives    : {len(negatives)} spans -> {GT_DIR / 'negatives_v1.json'}")

    if args.audit:
        audit(document, spans, REPO_ROOT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
