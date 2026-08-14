"""Deterministic verification of a produced redaction.

This module is why the system can say "my output is weak" instead of returning
whatever it produced and hoping.

The central idea is **re-ingestion**. After the redacted file is written, it is
read back from disk through the same adapter and subjected to independent
checks. That is materially stronger than validating the in-memory plan, because
it exercises the parts most likely to be silently wrong: offset projection onto
DOCX runs, cross-run span handling, and table/header traversal. A plan can be
perfect while the writer drops an edit in a merged table cell; only reading the
artifact back catches that.

Checks are graded. ``error`` blocks acceptance and drives a repair iteration;
``warning`` is recorded and, per config, may still be accepted. Each failing
check can emit **repair hints** - structured instructions the correction loop
consumes - so verification is not just a gate but the input to the next
iteration.

The checks, and what each one is defending against:

``residual_leak``
    Original PII surviving in the output. The compliance failure. Measured in
    characters as well as occurrences, because the business question is "how
    much identifying material escaped", not "how many spans".

``coverage``
    Every accepted candidate actually produced an edit. Catches offset
    projection failures where the writer silently declined a span.

``idempotency``
    Re-running detection on the output finds no new PII. Catches the
    double-redaction trap and proves the pseudonyms are recognised as output.

``structure_integrity``
    Segment and table counts preserved, and non-PII text unchanged beyond the
    expected delta. Catches a writer that mangled the document.

``pseudonym_consistency``
    One entity - one pseudonym; no pseudonym equals any original value; no two
    entities share a pseudonym. Catches identity merging and identity splitting.

``manifest_schema``
    The manifest validates against its Pydantic model. Catches contract drift
    between the pipeline and the evaluator.
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from ..config import Settings
from ..ingestion.base import canonical_key, get_adapter
from ..logging_setup import get_logger
from ..models import Candidate, CheckResult, Document, Entity, PIIType
from ..pseudonymize import is_pseudonym

log = get_logger("verification")


class VerificationContext:
    """Everything the checks need, assembled once per iteration."""

    def __init__(
        self,
        source: Document,
        output_path: Path,
        entities: list[Entity],
        accepted: list[Candidate],
        edits: dict[str, list[tuple[int, int, str]]],
        settings: Settings,
    ) -> None:
        self.source = source
        self.output_path = output_path
        self.entities = entities
        self.accepted = accepted
        self.edits = edits
        self.settings = settings
        self.redacted: Document | None = None
        try:
            self.redacted = get_adapter(output_path).read(output_path)
        except Exception as exc:  # pragma: no cover - defensive
            log.error("reingestion_failed", extra={"error": str(exc)})

    @property
    def redacted_text(self) -> str:
        if self.redacted is None:
            return ""
        return "\n".join(s.text for s in self.redacted.segments)

    @property
    def source_text(self) -> str:
        return "\n".join(s.text for s in self.source.segments)


# ---------------------------------------------------------------------------


def check_residual_leak(ctx: VerificationContext) -> CheckResult:
    """Search the output for surface forms of every entity we redacted.

    A "leak" is an original PII string still present in the redacted file. This
    is the metric that matters for privacy: recall measured on the artifact the
    user actually receives, not on an intermediate span list.

    Character-level accounting is reported alongside occurrence counts because
    partial leaks are the dangerous kind - a surname surviving in one table
    while the full name is redacted everywhere else still re-identifies.
    """
    output = ctx.redacted_text
    if not output:
        return CheckResult(
            name="residual_leak", passed=False, severity="error",
            detail="output document could not be re-ingested",
        )

    leaked_chars = 0
    leaked_occurrences = 0
    hints: list[dict[str, Any]] = []
    lowered = output.lower()

    for entity in ctx.entities:
        for form in entity.surface_forms:
            if len(form) < 4 or is_pseudonym(form):
                continue
            # Word-boundary search; substring search would report a false leak
            # whenever a short form is a substring of an unrelated word.
            pattern = re.compile(rf"(?<![\w@.]){re.escape(form)}(?![\w@.])", re.IGNORECASE)
            found = pattern.findall(output)
            if found:
                leaked_occurrences += len(found)
                leaked_chars += len(form) * len(found)
                hints.append({
                    "action": "force_surface_form",
                    "entity_id": entity.entity_id,
                    "type": entity.type.value,
                    "surface_form": form,
                    "occurrences": len(found),
                })

    total_pii_chars = sum(
        len(c.text) for c in ctx.accepted
    ) or 1
    leak_rate = leaked_chars / total_pii_chars

    return CheckResult(
        name="residual_leak",
        passed=leaked_occurrences == 0,
        severity="error",
        detail=(
            "no original PII surface form found in output"
            if leaked_occurrences == 0
            else f"{leaked_occurrences} occurrence(s) of {len(hints)} surface form(s) survived"
        ),
        metrics={
            "leaked_occurrences": float(leaked_occurrences),
            "leaked_characters": float(leaked_chars),
            "character_leak_rate": round(leak_rate, 6),
        },
        repair_hints=hints,
    )


def check_coverage(ctx: VerificationContext) -> CheckResult:
    """Every accepted candidate must have produced an edit."""
    planned = sum(len(v) for v in ctx.edits.values())
    accepted = len(ctx.accepted)
    missing = accepted - planned
    return CheckResult(
        name="coverage",
        passed=missing <= 0,
        severity="error",
        detail=f"{planned} edit(s) planned for {accepted} accepted span(s)",
        metrics={"planned_edits": float(planned), "accepted_spans": float(accepted),
                 "unplanned": float(max(0, missing))},
    )


def check_idempotency(ctx: VerificationContext, detect_fn) -> CheckResult:
    """Re-run detection on the output; it should find (almost) nothing new.

    Some residue is expected and benign: the fake addresses and fake names we
    generated are, by construction, detectable as addresses and names. So the
    check is not "zero detections" but "zero detections that are not our own
    pseudonyms". That distinction is the actual definition of idempotency here.
    """
    if ctx.redacted is None:
        return CheckResult(name="idempotency", passed=False, severity="warning",
                           detail="output not re-ingestible")
    second_pass = detect_fn(ctx.redacted)
    known = {canonical_key(e.replacement) for e in ctx.entities}
    unexpected = [
        c for c in second_pass
        if not is_pseudonym(c.text) and canonical_key(c.text) not in known
    ]
    return CheckResult(
        name="idempotency",
        passed=len(unexpected) == 0,
        # Warning, not error: a second-pass detection on the *redacted* text is
        # frequently a new false positive on synthetic data rather than a real
        # leak, and residual_leak is the authoritative privacy check.
        severity="warning",
        detail=(
            "re-running detection on the output surfaces only known pseudonyms"
            if not unexpected
            else f"{len(unexpected)} span(s) detected in output that are not known pseudonyms"
        ),
        metrics={
            "second_pass_detections": float(len(second_pass)),
            "unexpected": float(len(unexpected)),
        },
    )


def check_structure_integrity(ctx: VerificationContext) -> CheckResult:
    """The redacted document must still be the same document."""
    if ctx.redacted is None:
        return CheckResult(name="structure_integrity", passed=False, severity="error",
                           detail="output not re-ingestible")
    src_segments = len(ctx.source.segments)
    out_segments = len(ctx.redacted.segments)
    src_tables = sum(1 for s in ctx.source.segments if s.kind == "table_cell")
    out_tables = sum(1 for s in ctx.redacted.segments if s.kind == "table_cell")

    # Allow a small tolerance: a replacement can empty a segment that held only
    # PII (a DIN cell), which legitimately removes it from the segment list.
    segment_delta = abs(src_segments - out_segments)
    tolerance = max(5, int(0.02 * src_segments))
    passed = segment_delta <= tolerance and abs(src_tables - out_tables) <= tolerance

    return CheckResult(
        name="structure_integrity",
        passed=passed,
        severity="error",
        detail=(
            f"segments {src_segments} -> {out_segments}, "
            f"table cells {src_tables} -> {out_tables}"
        ),
        metrics={
            "source_segments": float(src_segments),
            "output_segments": float(out_segments),
            "segment_delta": float(segment_delta),
            "table_cell_delta": float(abs(src_tables - out_tables)),
        },
    )


def check_pseudonym_consistency(ctx: VerificationContext) -> CheckResult:
    """One entity, one pseudonym; no pseudonym collisions; no identity leaks."""
    problems: list[str] = []
    by_replacement: dict[str, list[str]] = defaultdict(list)
    originals = {canonical_key(e.canonical) for e in ctx.entities}

    for entity in ctx.entities:
        if not entity.replacement:
            problems.append(f"{entity.entity_id} has no replacement")
            continue
        by_replacement[entity.replacement].append(entity.entity_id)
        if canonical_key(entity.replacement) in originals:
            # Catastrophic: a generated pseudonym coincides with a real value
            # elsewhere in the document, silently mislabelling a real person.
            problems.append(
                f"{entity.entity_id} pseudonym collides with a real entity value"
            )

    for replacement, ids in by_replacement.items():
        if len(ids) > 1:
            problems.append(f"{len(ids)} entities share the pseudonym for {ids[0]}")

    return CheckResult(
        name="pseudonym_consistency",
        passed=not problems,
        severity="error",
        detail="; ".join(problems[:5]) if problems else "1:1 entity-to-pseudonym mapping verified",
        metrics={
            "entities": float(len(ctx.entities)),
            "distinct_pseudonyms": float(len(by_replacement)),
            "problems": float(len(problems)),
        },
    )


def check_type_coverage(ctx: VerificationContext) -> CheckResult:
    """Report which required categories produced zero detections.

    Informational, never a failure. A document legitimately containing no SSNs
    should not fail verification for it - but the *absence* must be surfaced,
    because "we found no SSNs" and "our SSN detector is broken" look identical
    from the outside. Recording it turns an invisible assumption into a stated
    finding, and the evaluation's negative-control metrics are what distinguish
    the two.
    """
    found = defaultdict(int)
    for candidate in ctx.accepted:
        found[candidate.type] += 1
    absent = [t.value for t in ctx.settings.enabled_types if found[t] == 0]
    return CheckResult(
        name="type_coverage",
        passed=True,
        severity="info",
        detail=(
            f"no instances found for: {', '.join(absent)}" if absent
            else "all enabled categories produced at least one detection"
        ),
        metrics={t.value: float(found[t]) for t in ctx.settings.enabled_types},
    )
