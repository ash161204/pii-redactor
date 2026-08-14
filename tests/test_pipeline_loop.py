"""The verification loop, evaluation machinery, and end-to-end behaviour."""

from __future__ import annotations

from pathlib import Path

import pytest

from piiredact.config import load_settings
from piiredact.evaluation.matcher import Span, character_leak, match
from piiredact.evaluation.metrics import PRF, evaluate
from piiredact.ingestion.base import canonical_key, canonicalize
from piiredact.pipeline import RedactionPipeline


class TestCanonicalisation:
    def test_collapses_whitespace_variants(self):
        # The PDF-to-DOCX conversion emits non-breaking spaces and doubled
        # spaces. Ground truth and predictions must land on identical offsets.
        assert canonicalize("Sarthak\u00a0 Malvadkar") == "Sarthak Malvadkar"
        assert canonicalize("BID/OFFE  R") == "BID/OFFE R"

    def test_normalises_typographic_punctuation(self):
        assert canonicalize("Pune \u2013 411 004") == "Pune - 411 004"
        assert canonicalize("\u201cCompany\u201d") == '"Company"'

    def test_canonical_key_ignores_case_and_punctuation(self):
        assert canonical_key("KUSHAL  SUBBAYYA HEGDE") == canonical_key(
            "Kushal Subbayya Hegde")


class TestMatcher:
    def test_strict_requires_exact_offsets(self):
        gold = [Span("p0", 0, 10, "PERSON", "Lokesh Sha")]
        pred = [Span("p0", 0, 11, "PERSON", "Lokesh Shah")]
        assert match(gold, pred, mode="strict").tp == 0
        assert match(gold, pred, mode="relaxed").tp == 1

    def test_type_mismatch_never_matches(self):
        gold = [Span("p0", 0, 11, "PERSON", "Lokesh Shah")]
        pred = [Span("p0", 0, 11, "COMPANY", "Lokesh Shah")]
        assert match(gold, pred, mode="relaxed").tp == 0

    def test_one_to_one_assignment(self):
        # Two predictions over one gold span must not both count as correct.
        gold = [Span("p0", 0, 20, "ADDRESS", "x" * 20)]
        pred = [Span("p0", 0, 18, "ADDRESS"), Span("p0", 1, 19, "ADDRESS")]
        result = match(gold, pred, mode="relaxed")
        assert result.tp == 1 and result.fp == 1

    def test_character_leak_counts_uncovered_characters(self):
        gold = [Span("p0", 0, 20, "ADDRESS", "x" * 20)]
        pred = [Span("p0", 0, 15, "ADDRESS")]
        leaked, total = character_leak(gold, pred)
        assert (leaked, total) == (5, 20)

    def test_character_leak_is_type_agnostic(self):
        # A character covered by a differently-typed prediction is still
        # redacted, so it has not leaked. Mistyping is a quality problem, not a
        # privacy breach.
        gold = [Span("p0", 0, 10, "ADDRESS", "y" * 10)]
        pred = [Span("p0", 0, 10, "COMPANY")]
        assert character_leak(gold, pred)[0] == 0


class TestMetrics:
    def test_prf_arithmetic(self):
        prf = PRF.from_counts(tp=8, fp=2, fn=2)
        assert prf.precision == 0.8 and prf.recall == 0.8 and prf.f1 == 0.8

    def test_empty_category_does_not_crash(self):
        assert PRF.from_counts(0, 0, 0).f1 == 0.0

    def test_negative_control_violation_detected(self):
        gold: list[Span] = []
        pred = [Span("p0", 0, 21, "SSN", "U28129PN1979PLC141032")]
        negatives = [Span("p0", 0, 21, "corporate_identity_number",
                          "U28129PN1979PLC141032")]
        report = evaluate(gold, pred, {"p0": "U28129PN1979PLC141032"}, negatives)
        assert report.negative_control_fpr == 1.0


class TestLoopControl:
    def test_iteration_ceiling_is_respected(self, repo_root, tmp_path):
        settings = load_settings(overrides={"loop": {"max_iterations": 1}})
        source = tmp_path / "in.txt"
        source.write_text(
            "Contact Person: Lokesh Shah\nEmail: lokesh.shah@example.org\n"
            "Telephone: +91 22 40094400\n",
            encoding="utf-8",
        )
        pipeline = RedactionPipeline(settings, repo_root)
        result = pipeline.run(source, tmp_path / "out.txt")
        assert len(result.manifest.iterations) == 1

    def test_dry_run_writes_nothing(self, repo_root, tmp_path):
        source = tmp_path / "in.txt"
        source.write_text("Email: someone@example.org\n", encoding="utf-8")
        output = tmp_path / "out.txt"
        result = RedactionPipeline(load_settings(), repo_root).run(
            source, output, dry_run=True)
        assert not output.exists()
        assert result.manifest.accepted

    def test_manifest_never_contains_raw_pii(self, repo_root, tmp_path):
        source = tmp_path / "in.txt"
        source.write_text(
            "Contact Person: Lokesh Shah\nEmail: lokesh.shah@kshinternational.com\n",
            encoding="utf-8",
        )
        result = RedactionPipeline(load_settings(), repo_root).run(
            source, tmp_path / "out.txt")
        blob = result.manifest.model_dump_json()
        assert "Lokesh Shah" not in blob
        assert "lokesh.shah@kshinternational.com" not in blob

    def test_acceptance_reason_is_always_recorded(self, repo_root, tmp_path):
        source = tmp_path / "in.txt"
        source.write_text("Email: a@b.org\n", encoding="utf-8")
        result = RedactionPipeline(load_settings(), repo_root).run(
            source, tmp_path / "out.txt")
        assert result.manifest.acceptance_reason


class TestEndToEnd:
    def test_text_document_is_redacted_consistently(self, repo_root, tmp_path):
        source = tmp_path / "in.txt"
        source.write_text(
            "Kushal Subbayya Hegde is the Chairman.\n"
            "Kushal Subbayya Hegde holds shares.\n"
            "Email: cs.connect@kshinternational.com\n"
            "CIN: U28129PN1979PLC141032\n",
            encoding="utf-8",
        )
        output = tmp_path / "out.txt"
        RedactionPipeline(load_settings(), repo_root).run(source, output)
        text = output.read_text(encoding="utf-8")

        assert "Kushal Subbayya Hegde" not in text
        assert "cs.connect@kshinternational.com" not in text
        # The red herring must survive: it identifies a company, not a person.
        assert "U28129PN1979PLC141032" in text
        # And the same person must be the same fake person on both lines.
        lines = [ln for ln in text.splitlines() if "Chairman" in ln or "holds shares" in ln]
        names = [ln.split(" is the")[0] if "Chairman" in ln else ln.split(" holds")[0]
                 for ln in lines]
        assert len(set(names)) == 1, "one person must map to one pseudonym"

    def test_running_twice_is_idempotent(self, repo_root, tmp_path):
        source = tmp_path / "in.txt"
        source.write_text("Email: cs.connect@kshinternational.com\n", encoding="utf-8")
        first = tmp_path / "a.txt"
        second = tmp_path / "b.txt"
        pipeline = RedactionPipeline(load_settings(), repo_root)
        pipeline.run(source, first)
        RedactionPipeline(load_settings(), repo_root).run(first, second)
        assert first.read_text() == second.read_text(), (
            "re-running on already-redacted output must be a no-op"
        )


@pytest.mark.slow
class TestSuppliedDocument:
    def test_full_document_accepted_with_zero_residual_leaks(self, repo_root, rhp_docx, tmp_path):
        result = RedactionPipeline(load_settings(), repo_root).run(
            rhp_docx, tmp_path / "redacted.docx")
        leak = next(
            check for check in result.manifest.iterations[-1].checks
            if check.name == "residual_leak"
        )
        assert leak.passed, leak.detail
        assert result.manifest.accepted

    def test_precision_control_categories_stay_empty(self, repo_root, rhp_docx, tmp_path):
        # The document contains no SSNs, cards, IPs or DOBs. Any detection is a
        # false positive.
        result = RedactionPipeline(load_settings(), repo_root).run(
            rhp_docx, tmp_path / "redacted.docx", dry_run=True)
        for category in ("SSN", "CREDIT_CARD", "IP_ADDRESS", "DOB"):
            assert result.manifest.type_counts.get(category, 0) == 0, category
