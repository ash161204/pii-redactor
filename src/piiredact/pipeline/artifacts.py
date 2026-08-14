"""Run artifacts: manifest, audit trail, spans export.

Three files are written next to the redacted document, each answering a
different question:

``<name>.manifest.json``
    What was produced, what was checked, what failed, what was corrected, and
    why the accepted output was accepted. Privacy-safe: entities appear as
    salted hashes plus their pseudonyms, never as original values.

``<name>.audit.md``
    The same story in human-readable form, including a sample of *rejected*
    candidates with the rule that rejected them. This is the precision
    argument made inspectable - a reviewer can see the red herrings the system
    considered and deliberately declined.

``<name>.spans.json``
    The accepted spans, for the evaluation harness. This is the contract
    between the generator and the judge; it deliberately contains only offsets
    and types, so scoring never depends on the detector's internal reasoning.

The ``allow_raw_pii_in_artifacts`` setting gates whether original values may
appear anywhere. It is ``false`` by default: a redaction tool that writes the
secrets it removed into a JSON file beside the output has not removed them.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..config import Settings
from ..logging_setup import get_logger
from ..models import Candidate, Entity, RunManifest

log = get_logger("pipeline.artifacts")


def write_artifacts(
    output_path: Path,
    manifest: RunManifest,
    entities: list[Entity],
    accepted: list[Candidate],
    rejected: list[Candidate],
    settings: Settings,
) -> dict[str, Path]:
    stem = output_path.with_suffix("")
    written: dict[str, Path] = {}

    if settings.output.manifest:
        path = Path(f"{stem}.manifest.json")
        path.write_text(
            json.dumps(manifest.model_dump(mode="json"), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        written["manifest"] = path

    if settings.output.spans_export:
        path = Path(f"{stem}.spans.json")
        payload = {
            "schema_version": "1.0.0",
            "run_id": manifest.run_id,
            "source_sha256": manifest.source_sha256,
            "config_fingerprint": manifest.config_fingerprint,
            "spans": [
                {
                    "segment_id": c.segment_id,
                    "start": c.start,
                    "end": c.end,
                    "type": c.type.value,
                    "detector": c.detector,
                    "confidence": round(c.confidence, 4),
                    **(
                        {"text": c.text}
                        if settings.output.allow_raw_pii_in_artifacts
                        else {}
                    ),
                }
                for c in accepted
            ],
        }
        path.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
        written["spans"] = path

    if settings.output.audit_trail:
        path = Path(f"{stem}.audit.md")
        path.write_text(
            _render_audit(manifest, entities, accepted, rejected, settings),
            encoding="utf-8",
        )
        written["audit"] = path

    log.info("artifacts_written", extra={"files": {k: str(v) for k, v in written.items()}})
    return written


def _render_audit(
    manifest: RunManifest,
    entities: list[Entity],
    accepted: list[Candidate],
    rejected: list[Candidate],
    settings: Settings,
) -> str:
    lines: list[str] = []
    add = lines.append

    add(f"# Redaction audit trail — run `{manifest.run_id}`")
    add("")
    add(f"- **Source**: `{Path(manifest.source_file).name}`")
    add(f"- **SHA-256**: `{manifest.source_sha256[:32]}…`")
    add(f"- **Output**: `{Path(manifest.output_file).name}`")
    add(f"- **Config fingerprint**: `{manifest.config_fingerprint}`")
    add(f"- **Pseudonym seed fingerprint**: `{manifest.pseudonym_seed_fingerprint}`")
    add(f"- **Created**: {manifest.created_at.isoformat()}")
    add("")
    add(
        "The config and seed fingerprints are what make this run reproducible: "
        "the same source, config and seed produce a byte-identical output "
        "document on any machine."
    )
    add("")

    add("## Outcome")
    add("")
    verdict = "ACCEPTED" if manifest.accepted else "NOT ACCEPTED"
    add(f"**{verdict}** — {manifest.acceptance_reason}")
    add("")

    add("## Document")
    add("")
    for key, value in manifest.document_stats.items():
        add(f"- {key}: {value:,}")
    add("")

    add("## Detections by category")
    add("")
    add("| Category | Occurrences redacted | Distinct entities |")
    add("|---|---:|---:|")
    entity_counts: dict[str, int] = {}
    for entity in entities:
        entity_counts[entity.type.value] = entity_counts.get(entity.type.value, 0) + 1
    for pii_type in sorted(set(manifest.type_counts) | set(entity_counts)):
        add(f"| {pii_type} | {manifest.type_counts.get(pii_type, 0):,} "
            f"| {entity_counts.get(pii_type, 0):,} |")
    add("")
    absent = [
        t.value for t in settings.enabled_types
        if manifest.type_counts.get(t.value, 0) == 0
    ]
    if absent:
        add(
            f"Categories with **no instances found**: {', '.join(absent)}. "
            "This is a finding, not a silent gap — these categories are covered "
            "by negative-control tests in the evaluation suite, so 'found "
            "nothing' is distinguishable from 'detector is broken'."
        )
        add("")

    add("## Iteration history")
    add("")
    add(
        "Each iteration detects, applies, then **re-reads the written document** "
        "and verifies it. A failing check emits targeted repair hints that drive "
        "the next iteration."
    )
    add("")
    for record in manifest.iterations:
        status = "passed" if record.passed else "failed"
        add(f"### Iteration {record.iteration} — {status} "
            f"({record.duration_seconds:.1f}s)")
        add("")
        add(f"- candidates proposed: {record.candidates_proposed:,}")
        add(f"- candidates accepted: {record.candidates_accepted:,}")
        add(f"- entities linked: {record.entities:,}")
        add(f"- replacements applied: {record.replacements_applied:,}")
        add("")
        add("| Check | Severity | Result | Detail |")
        add("|---|---|---|---|")
        for check in record.checks:
            mark = "pass" if check.passed else "**FAIL**"
            add(f"| {check.name} | {check.severity} | {mark} | {check.detail} |")
        add("")
        if record.repairs_applied:
            add("**Corrections applied for the next iteration:**")
            add("")
            for repair in record.repairs_applied[:20]:
                add(f"- {repair}")
            if len(record.repairs_applied) > 20:
                add(f"- …and {len(record.repairs_applied) - 20} more")
            add("")

    add("## Entity register")
    add("")
    add(
        "Original values are **not** recorded. Each entity is identified by a "
        "salted BLAKE2b hash, so an auditor holding the source document can "
        "confirm a specific value was handled, while the register itself "
        "discloses nothing."
    )
    add("")
    add("| Entity | Type | Source hash | Replacement | Occurrences |")
    add("|---|---|---|---|---:|")
    for record in sorted(
        manifest.entities, key=lambda e: (-e["occurrences"], e["entity_id"])
    )[:60]:
        add(f"| {record['entity_id']} | {record['type']} | "
            f"`{record['source_hash'][:24]}…` | {record['replacement']} "
            f"| {record['occurrences']} |")
    if len(manifest.entities) > 60:
        add(f"| … | | | | {len(manifest.entities) - 60} more |")
    add("")

    add("## Rejected candidates (the precision story)")
    add("")
    add(
        "Values the system considered and declined, with the rule that declined "
        "them. In a Red Herring Prospectus most of these are regulatory "
        "identifiers that a naive detector would have redacted, corrupting the "
        "document without protecting anyone. Digits are masked as `#`."
    )
    add("")
    add("| Decision | Type | Detector | Preview | Reason |")
    add("|---|---|---|---|---|")
    for sample in manifest.rejected_samples[:40]:
        add(f"| {sample['decision'].split('.')[-1]} | {sample['type']} "
            f"| {sample['detector']} | `{sample['preview']}` | {sample['reason']} |")
    add("")
    add(f"Total candidates rejected in the final iteration: **{len(rejected):,}**.")
    add("")

    if manifest.warnings:
        add("## Warnings")
        add("")
        for warning in manifest.warnings:
            add(f"- {warning}")
        add("")

    return "\n".join(lines)
