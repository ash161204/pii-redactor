"""The pipeline orchestrator - detection, application, verification, repair.

Control flow
------------
::

    ingest
      |
      +--> pass 1 detection      (independent detector strategies)
      +--> negative-control veto (explicit "not PII" rules)
      +--> span resolution       (overlap conflict resolution)
      +--> entity linking        (surface forms -> referents)
      +--> alias table
      +--> pass 2 detection      (aliases of confirmed entities)
      +--> re-resolve, re-link
      +--> adjudication          (optional, low-confidence spans only)
      +--> pseudonym assignment
      |
      +--> apply  ------------------------------+
      |                                         |
      +--> verify (re-ingest the artifact)      | repair
      |      |                                  |
      |      +-- all errors pass? --> ACCEPT    |
      |      +-- failures + hints --------------+
      |
      +--> (iteration limit / no progress) --> ACCEPT-WITH-WARNINGS or FAIL

Why the loop is bounded, and how it stops
-----------------------------------------
An unbounded correction loop is a liability: some leaks are structurally
unfixable (PII rendered inside an embedded image, which this document contains
as logos), and retrying them forever burns cost and never converges. Three
independent stopping criteria:

1.  ``max_iterations`` - a hard ceiling.
2.  **No progress** - if an iteration does not reduce the leak count, repeating
    it will not either; the loop exits and the residue is reported.
3.  **Clean verification** - all ``error``-severity checks pass.

Every iteration is recorded in the manifest, so the final artifact answers what
was produced, what was checked, what failed, what was corrected, and why the
accepted output was accepted - without re-running anything.

Repair strategy
---------------
Repairs are *targeted*, driven by the ``repair_hints`` a failing check emits,
not a blunt "lower every threshold and try again". The dominant hint is
``force_surface_form``: a specific string of a specific known entity survived,
so that literal string is registered for forced replacement on the next
iteration. This converges because the hint names an exact string rather than
asking the detectors to get luckier.

Crucially, each iteration re-applies edits to the **pristine source document**,
never to the previous iteration's output. Editing an edited document would
compound offset drift and risk redacting the pseudonyms produced last round.
"""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from ..adjudication.base import Adjudicator, build_adjudicator
from ..config import Settings
from ..detection.alias import AliasExpansionDetector
from ..detection.base import DetectorRegistry
from ..ingestion.base import DocumentAdapter, get_adapter
from ..logging_setup import get_logger
from ..models import (
    Candidate, CheckResult, Decision, Document, Entity, IterationRecord,
    PIIType, RunManifest, Segment,
)
from ..pseudonymize import Pseudonymizer
from ..resolution import EntityLinker, NegativeControlGate, SpanMerger
from ..verification import checks as C
from ..verification.checks import VerificationContext

log = get_logger("pipeline")

#: Segments with no capital letters and no structural markers cannot contain a
#: person, company or address. Skipping NER on them costs nothing in recall and
#: removes ~40% of segments from the expensive path on the supplied RHP.
_FAST_PATH_SIGNAL = re.compile(r"[A-Z]|@|\+\d|\d{3}[\s\-]?\d{3}")


class RedactionResult:
    def __init__(
        self,
        manifest: RunManifest,
        entities: list[Entity],
        accepted: list[Candidate],
        rejected: list[Candidate],
        output_path: Path,
    ) -> None:
        self.manifest = manifest
        self.entities = entities
        self.accepted = accepted
        self.rejected = rejected
        self.output_path = output_path

    @property
    def accepted_ok(self) -> bool:
        return self.manifest.accepted


class RedactionPipeline:
    def __init__(self, settings: Settings, repo_root: Path) -> None:
        self.settings = settings
        self.repo_root = repo_root
        self.registry = DetectorRegistry(settings)
        self.gate = NegativeControlGate(settings, repo_root)
        self.merger = SpanMerger(settings)
        self.linker = EntityLinker()
        self.adjudicator: Adjudicator = build_adjudicator(settings, repo_root)
        #: Populated by repair hints; forces literal replacement next iteration.
        self._forced_forms: dict[str, tuple[PIIType, str]] = {}
        self._cache: dict[str, list[Candidate]] = {}

    # =================================================================
    def run(self, source: Path, output: Path, dry_run: bool = False) -> RedactionResult:
        adapter = get_adapter(source)
        document = adapter.read(source)

        # Derive per-document negative controls before any detection runs.
        # This is the eval-first loop feeding back into the architecture: the
        # first evaluation showed COMPANY precision was being destroyed by the
        # prospectus's own defined terms, so the document's glossary is now
        # harvested and used to veto them.
        defined_terms = self.gate.load_glossary(document)
        log.info("glossary_loaded", extra={"defined_terms": defined_terms})

        manifest = RunManifest(
            run_id=uuid.uuid4().hex[:12],
            source_file=str(source),
            source_sha256=_sha256(source),
            output_file=str(output),
            config_fingerprint=self.settings.fingerprint,
            pseudonym_seed_fingerprint="",
            document_stats={
                "segments": len(document.segments),
                "characters": document.total_chars,
                "table_cells": sum(1 for s in document.segments if s.kind == "table_cell"),
            },
        )

        entities: list[Entity] = []
        accepted: list[Candidate] = []
        rejected: list[Candidate] = []
        previous_leaks = float("inf")

        for iteration in range(1, self.settings.loop.max_iterations + 1):
            started = time.perf_counter()
            log.info("iteration_start", extra={"iteration": iteration,
                                               "forced_forms": len(self._forced_forms)})

            all_candidates = self._detect(document)
            accepted, rejected, entities, proposed_total = self._resolve(
                document, all_candidates
            )

            pseudonymizer = Pseudonymizer(self.settings)
            pseudonymizer.assign_all(entities)
            manifest.pseudonym_seed_fingerprint = pseudonymizer.seed_fingerprint

            edits = self._build_edits(accepted, entities)

            if dry_run:
                record = IterationRecord(
                    iteration=iteration,
                    candidates_proposed=proposed_total,
                    candidates_accepted=len(accepted),
                    entities=len(entities),
                    replacements_applied=sum(len(v) for v in edits.values()),
                    checks=[CheckResult(name="dry_run", passed=True, severity="info",
                                        detail="no document written")],
                    passed=True,
                    duration_seconds=round(time.perf_counter() - started, 3),
                )
                manifest.iterations.append(record)
                manifest.accepted = True
                manifest.acceptance_reason = "dry-run: analysis only, no output written"
                break

            adapter.write(source, output, edits)

            results = self._verify(document, output, entities, accepted, edits)
            errors = [r for r in results if not r.passed and r.severity == "error"]
            leaks = next(
                (r.metrics.get("leaked_occurrences", 0.0) for r in results
                 if r.name == "residual_leak"), 0.0,
            )
            repairs = self._plan_repairs(results, entities)

            record = IterationRecord(
                iteration=iteration,
                candidates_proposed=proposed_total,
                candidates_accepted=len(accepted),
                entities=len(entities),
                replacements_applied=sum(len(v) for v in edits.values()),
                checks=results,
                repairs_applied=repairs,
                passed=not errors,
                duration_seconds=round(time.perf_counter() - started, 3),
            )
            manifest.iterations.append(record)

            log.info("iteration_end", extra={
                "iteration": iteration, "errors": len(errors),
                "leaks": leaks, "repairs": len(repairs),
                "duration_s": record.duration_seconds,
            })

            # --- stopping criteria ---------------------------------------
            if not errors:
                manifest.accepted = True
                manifest.acceptance_reason = (
                    f"iteration {iteration}: all error-severity checks passed "
                    f"({len(accepted)} spans, {len(entities)} entities, 0 residual leaks)"
                )
                break

            if not repairs:
                manifest.accepted = self.settings.loop.accept_with_warnings and leaks == 0
                manifest.acceptance_reason = (
                    f"iteration {iteration}: {len(errors)} check(s) failed and no "
                    f"actionable repair was available; stopping rather than looping"
                )
                break

            if self.settings.loop.stop_on_no_progress and leaks >= previous_leaks:
                manifest.accepted = False
                manifest.acceptance_reason = (
                    f"iteration {iteration}: leak count did not improve "
                    f"({previous_leaks:.0f} -> {leaks:.0f}); stopped to avoid an "
                    f"unproductive loop"
                )
                break
            previous_leaks = leaks

            if iteration == self.settings.loop.max_iterations:
                manifest.accepted = False
                manifest.acceptance_reason = (
                    f"iteration limit ({self.settings.loop.max_iterations}) reached "
                    f"with {int(leaks)} residual leak occurrence(s)"
                )

        # -----------------------------------------------------------------
        manifest.entities = [
            e.redacted_dump(self.settings.pseudonyms.seed) for e in entities
        ]
        manifest.type_counts = _count_by_type(accepted)
        manifest.rejected_samples = _rejection_summary(rejected)
        if not self.registry.first_pass:
            manifest.warnings.append("no detectors enabled")
        return RedactionResult(manifest, entities, accepted, rejected, output)

    # =================================================================
    def _detect(self, document: Document) -> list[Candidate]:
        """Pass 1: independent detectors over every segment."""
        candidates: list[Candidate] = []
        self._cache.clear()
        skipped = 0

        for segment in document.segments:
            fingerprint = segment.fingerprint
            cached = self._cache.get(fingerprint)
            if cached is not None:
                # Boilerplate cache: the RHP repeats whole contact blocks
                # verbatim (the HDFC block appears three times). Re-detecting
                # identical text is pure waste; rebind the cached spans to this
                # segment id instead.
                candidates.extend(
                    c.model_copy(update={"segment_id": segment.id}) for c in cached
                )
                continue

            if self.settings.fast_path_filter and not _FAST_PATH_SIGNAL.search(segment.text):
                skipped += 1
                self._cache[fingerprint] = []
                continue

            found: list[Candidate] = []
            for detector in self.registry.first_pass:
                try:
                    found.extend(detector.detect(segment))
                except Exception as exc:
                    # One bad detector must not abort a redaction run. The
                    # failure is recorded, that detector contributes nothing for
                    # this segment, and everything else proceeds.
                    log.error("detector_failed", extra={
                        "detector": detector.name, "segment": segment.id,
                        "error": str(exc),
                    })
            self._cache[fingerprint] = [
                c.model_copy(update={"segment_id": "__cache__"}) for c in found
            ]
            candidates.extend(found)

        candidates.extend(self._forced_candidates(document))
        log.info("pass1_complete", extra={
            "candidates": len(candidates), "segments_skipped_fast_path": skipped,
        })
        return candidates

    def _forced_candidates(self, document: Document) -> list[Candidate]:
        """Materialise repair hints as literal, maximum-confidence candidates."""
        if not self._forced_forms:
            return []
        out: list[Candidate] = []
        for form, (pii_type, entity_id) in self._forced_forms.items():
            pattern = re.compile(rf"(?<![\w@.]){re.escape(form)}(?![\w@.])", re.IGNORECASE)
            for segment in document.segments:
                for match in pattern.finditer(segment.text):
                    out.append(Candidate(
                        segment_id=segment.id, start=match.start(), end=match.end(),
                        text=segment.text[match.start():match.end()],
                        type=pii_type, detector="repair_forced", confidence=1.0,
                        evidence=f"forced by repair loop: leaked form of {entity_id}",
                    ))
        log.info("forced_candidates", extra={"forms": len(self._forced_forms),
                                             "occurrences": len(out)})
        return out

    # -----------------------------------------------------------------
    def _resolve(
        self, document: Document, candidates: list[Candidate]
    ) -> tuple[list[Candidate], list[Candidate], list[Entity], int]:
        segment_text = {s.id: s.text for s in document.segments}

        self.gate.apply(candidates, segment_text)
        accepted = self.merger.resolve(candidates)
        entities, _ = self.linker.link(accepted)

        # --- pass 2: aliases of confirmed entities ------------------------
        if self.registry.second_pass:
            document_text = "\n".join(segment_text.values())
            alias_table = AliasExpansionDetector.build_alias_table(
                entities, document_text, self.settings
            )
            if alias_table:
                context = {"aliases": alias_table}
                pass2: list[Candidate] = []
                for segment in document.segments:
                    for detector in self.registry.second_pass:
                        try:
                            pass2.extend(detector.detect_with_context(segment, context))
                        except Exception as exc:
                            log.error("second_pass_failed", extra={
                                "detector": detector.name, "error": str(exc)})
                if pass2:
                    # Re-resolve the union so pass-2 spans compete with pass-1
                    # spans under the same conflict-resolution policy rather
                    # than being appended blindly.
                    for candidate in candidates:
                        candidate.decision = None
                        candidate.decision_reason = ""
                    combined = candidates + pass2
                    self.gate.apply(combined, segment_text)
                    accepted = self.merger.resolve(combined)
                    entities, _ = self.linker.link(accepted)
                    candidates = combined

        # --- optional adjudication of low-confidence spans ----------------
        accepted, entities = self._adjudicate(accepted, entities, segment_text)

        rejected = [c for c in candidates if c.decision not in (None, Decision.ACCEPTED)]
        return accepted, rejected, entities, len(candidates)

    def _adjudicate(self, accepted, entities, segment_text):
        threshold = self.settings.thresholds.adjudicate_below
        borderline = [c for c in accepted if c.confidence < threshold]
        if not borderline or not self.adjudicator.enabled:
            return accepted, entities
        verdicts = self.adjudicator.review(borderline, segment_text)
        dropped = 0
        for candidate in borderline:
            key = f"{candidate.segment_id}:{candidate.start}:{candidate.end}"
            verdict = verdicts.get(key)
            if verdict is False:
                candidate.decision = Decision.REJECTED_ADJUDICATOR
                candidate.decision_reason = "adjudicator judged not-PII"
                dropped += 1
        if dropped:
            accepted = [c for c in accepted if c.decision is Decision.ACCEPTED]
            entities, _ = self.linker.link(accepted)
            log.info("adjudication_applied", extra={
                "reviewed": len(borderline), "rejected": dropped})
        return accepted, entities

    # -----------------------------------------------------------------
    def _build_edits(
        self, accepted: list[Candidate], entities: list[Entity]
    ) -> dict[str, list[tuple[int, int, str]]]:
        by_key: dict[str, Entity] = {}
        for entity in entities:
            for form in entity.surface_forms:
                by_key.setdefault(_form_key(form, entity.type), entity)

        edits: dict[str, list[tuple[int, int, str]]] = {}
        unmatched = 0
        for candidate in accepted:
            entity = by_key.get(_form_key(candidate.text, candidate.type))
            if entity is None or not entity.replacement:
                unmatched += 1
                continue
            edits.setdefault(candidate.segment_id, []).append(
                (candidate.start, candidate.end, entity.replacement)
            )
        if unmatched:
            log.warning("unmatched_candidates", extra={"count": unmatched})
        return edits

    # -----------------------------------------------------------------
    def _verify(self, document, output, entities, accepted, edits) -> list[CheckResult]:
        ctx = VerificationContext(document, output, entities, accepted, edits, self.settings)
        results = [
            C.check_residual_leak(ctx),
            C.check_coverage(ctx),
            C.check_structure_integrity(ctx),
            C.check_pseudonym_consistency(ctx),
            C.check_idempotency(ctx, self._detect),
            C.check_type_coverage(ctx),
        ]
        for result in results:
            log.info("check", extra={
                "check": result.name, "passed": result.passed,
                "severity": result.severity, "detail": result.detail,
            })
        return results

    def _plan_repairs(self, results: list[CheckResult], entities: list[Entity]) -> list[str]:
        by_id = {e.entity_id: e for e in entities}
        applied: list[str] = []
        for result in results:
            if result.passed:
                continue
            for hint in result.repair_hints:
                if hint.get("action") != "force_surface_form":
                    continue
                form = hint["surface_form"]
                if form in self._forced_forms:
                    continue  # already forced and still leaking: not actionable
                entity = by_id.get(hint["entity_id"])
                if entity is None:
                    continue
                self._forced_forms[form] = (entity.type, entity.entity_id)
                applied.append(
                    f"force literal replacement of a leaked {entity.type.value} "
                    f"surface form ({hint['occurrences']} occurrence(s))"
                )
        return applied


# ---------------------------------------------------------------------------
def _form_key(text: str, pii_type: PIIType) -> str:
    from ..ingestion.base import canonical_key
    from ..resolution.entity_linker import _company_key

    if pii_type is PIIType.COMPANY:
        return f"{pii_type.value}|{_company_key(text)}"
    if pii_type is PIIType.EMAIL:
        return f"{pii_type.value}|{text.strip().lower()}"
    if pii_type is PIIType.PHONE:
        return f"{pii_type.value}|{re.sub(r'[^0-9]', '', text)[-10:] or text.strip()}"
    return f"{pii_type.value}|{canonical_key(text)}"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _count_by_type(candidates: list[Candidate]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for candidate in candidates:
        counts[candidate.type.value] = counts.get(candidate.type.value, 0) + 1
    return counts


def _rejection_summary(rejected: list[Candidate], limit: int = 40) -> list[dict[str, Any]]:
    """Sample of rejected candidates - the precision story, made inspectable.

    Deliberately records the *reason* and the detector but only a truncated,
    type-tagged preview of the text, so the audit artifact demonstrates
    judgement without becoming a PII disclosure in its own right.
    """
    buckets: dict[str, list[Candidate]] = {}
    for candidate in rejected:
        buckets.setdefault(str(candidate.decision), []).append(candidate)
    out: list[dict[str, Any]] = []
    per_bucket = max(1, limit // max(1, len(buckets)))
    for decision, group in buckets.items():
        for candidate in group[:per_bucket]:
            out.append({
                "decision": decision,
                "type": candidate.type.value,
                "detector": candidate.detector,
                "reason": candidate.decision_reason,
                "preview": _preview(candidate.text, candidate.decision),
            })
    return out


#: Rejections whose value is, by the very rule that rejected it, not PII.
#: These can be shown in full - they are the point of the precision story.
_NON_PII_DECISIONS = frozenset({
    Decision.REJECTED_NEGATIVE_CONTROL,
    Decision.REJECTED_ALLOWLIST,
    Decision.REJECTED_ALREADY_PSEUDONYM,
})


def _preview(text: str, decision: Decision | None) -> str:
    """Audit preview that cannot become a disclosure.

    A candidate rejected *because it is a negative control* is by definition
    not personal data - a CIN, a SEBI registration, a defined term - so showing
    it is exactly what makes the precision argument inspectable. Digits are
    still masked so the reader cannot reconstruct an identifier verbatim.

    Everything else - overlap losers, low-confidence spans, adjudicator
    rejections - may well be real PII that simply lost a conflict. Those are
    masked in both letters and digits: the audit trail records that a decision
    was made and why, without becoming a second copy of the data the tool
    exists to remove.
    """
    if decision in _NON_PII_DECISIONS:
        masked = re.sub(r"\d", "#", text)
    else:
        masked = re.sub(r"[A-Za-z]", "x", re.sub(r"\d", "#", text))
    return masked[:32] + ("..." if len(masked) > 32 else "")
