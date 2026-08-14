"""Negative controls, glossary harvesting, span merging and entity linking."""

from __future__ import annotations

import pytest

from piiredact.detection.company import CompanySuffixDetector
from piiredact.models import Candidate, Decision, Document, PIIType, Segment
from piiredact.resolution import EntityLinker, NegativeControlGate, SpanMerger
from piiredact.resolution.glossary import GlossaryHarvester, normalised_keys


def candidate(text, start, pii_type, detector="t", conf=0.9, seg="p0"):
    return Candidate(segment_id=seg, start=start, end=start + len(text), text=text,
                     type=pii_type, detector=detector, confidence=conf)


class TestNegativeControls:
    @pytest.mark.parametrize("value,pii_type", [
        ("U28129PN1979PLC141032", PIIType.SSN),
        ("INM000013004", PIIType.PHONE),
        ("INR000004058", PIIType.NATIONAL_ID),
        ("M-140388", PIIType.NATIONAL_ID),
    ])
    def test_registry_identifiers_vetoed(self, settings, repo_root, value, pii_type):
        gate = NegativeControlGate(settings, repo_root)
        cand = candidate(value, 0, pii_type)
        gate.apply([cand], {"p0": value})
        assert cand.decision is Decision.REJECTED_NEGATIVE_CONTROL

    def test_allowlist_suppresses(self, settings, repo_root):
        gate = NegativeControlGate(settings, repo_root)
        text = "Securities and Exchange Board of India"
        cand = candidate(text, 0, PIIType.COMPANY)
        gate.apply([cand], {"p0": text})
        assert cand.decision is Decision.REJECTED_ALLOWLIST

    def test_genuine_pii_survives(self, settings, repo_root):
        gate = NegativeControlGate(settings, repo_root)
        text = "cs.connect@kshinternational.com"
        cand = candidate(text, 0, PIIType.EMAIL)
        gate.apply([cand], {"p0": text})
        assert cand.decision is None, "email must not be vetoed"


class TestGlossary:
    def test_harvests_defined_terms(self):
        segments = [
            Segment(id="p0", text="| **Term** | **Description** |", kind="table_cell"),
            Segment(id="p1", text="| --- | --- |", kind="table_cell"),
            Segment(id="p2", kind="table_cell",
                    text="| Promoter Group | Persons and entities constituting "
                         "the promoter group of our Company |"),
            Segment(id="p3", kind="table_cell",
                    text="| Corporate Promoter | Waterloo Industrial Park VI "
                         "Private Limited |"),
        ]
        terms = GlossaryHarvester().harvest(
            Document(source_path="x", source_format="markdown", segments=segments)
        )
        assert "promoter group" in terms
        # A defined term that *is* an incorporated entity must stay redactable:
        # the glossary names it, it does not neutralise it.
        assert "corporate promoter" in terms
        assert not any("waterloo" in t for t in terms)

    def test_does_not_harvest_data_tables(self):
        # The board-of-directors table has the same two-column shape. Without
        # the Term/Description header anchor it would poison the gazetteer with
        # real director names.
        segments = [
            Segment(id="p0", kind="table_cell",
                    text="| Kushal Subbayya Hegde | Chairman and Executive Director |"),
        ]
        terms = GlossaryHarvester().harvest(
            Document(source_path="x", source_format="markdown", segments=segments)
        )
        assert terms == set()

    def test_plural_and_determiner_normalisation(self):
        keys = normalised_keys("Anchor Investor")
        assert "anchor investors" in keys
        assert "the company" in normalised_keys("the Company")
        assert "company" in normalised_keys("the Company")


class TestSpanMerger:
    def test_longest_span_wins(self, settings):
        # An address must not be fragmented by a PERSON guess inside it.
        long_span = candidate("12 Buena Monte, Pashan, Pune", 0, PIIType.ADDRESS, conf=0.85)
        short_span = candidate("Buena Monte", 3, PIIType.PERSON, conf=0.80)
        accepted = SpanMerger(settings).resolve([long_span, short_span])
        assert [c.text for c in accepted] == ["12 Buena Monte, Pashan, Pune"]
        assert short_span.decision is Decision.REJECTED_OVERLAP

    def test_deterministic_detector_outranks_statistical(self, settings):
        email = candidate("sarthak.malvadkar@x.com", 0, PIIType.EMAIL, conf=0.99)
        person = candidate("sarthak.malvadkar@x.com", 0, PIIType.PERSON, conf=0.99)
        accepted = SpanMerger(settings).resolve([email, person])
        assert [c.type for c in accepted] == [PIIType.EMAIL]

    def test_non_overlapping_all_kept(self, settings):
        a = candidate("Lokesh Shah", 0, PIIType.PERSON)
        b = candidate("Soumavo Sarkar", 20, PIIType.PERSON)
        assert len(SpanMerger(settings).resolve([a, b])) == 2

    def test_below_threshold_rejected(self, settings):
        weak = candidate("Maybe Name", 0, PIIType.PERSON, conf=0.10)
        assert SpanMerger(settings).resolve([weak]) == []
        assert weak.decision is Decision.REJECTED_LOW_CONFIDENCE

    def test_resolution_is_deterministic(self, settings):
        spans = [
            candidate("Alpha Beta Gamma", 0, PIIType.COMPANY, "d1", 0.9),
            candidate("Beta Gamma", 6, PIIType.PERSON, "d2", 0.9),
            candidate("Alpha", 0, PIIType.COMPANY, "d3", 0.9),
        ]
        first = [c.text for c in SpanMerger(settings).resolve(list(spans))]
        for candidate_obj in spans:
            candidate_obj.decision = None
        second = [c.text for c in SpanMerger(settings).resolve(list(reversed(spans)))]
        assert first == second


class TestEntityLinker:
    def test_case_and_spacing_variants_unify(self):
        spans = [
            candidate("Kushal Subbayya Hegde", 0, PIIType.PERSON),
            candidate("KUSHAL SUBBAYYA HEGDE", 40, PIIType.PERSON),
        ]
        entities, _ = EntityLinker().link(spans)
        assert len(entities) == 1
        assert entities[0].occurrences == 2

    def test_contraction_links_to_full_name(self):
        spans = [
            candidate("Rajesh Kushal Hegde", 0, PIIType.PERSON),
            candidate("Rajesh Hegde", 40, PIIType.PERSON),
        ]
        entities, _ = EntityLinker().link(spans)
        assert len(entities) == 1, "contraction must link to the full name"
        assert entities[0].canonical == "Rajesh Kushal Hegde"

    def test_different_people_sharing_a_token_stay_separate(self):
        # "Kushal Subbayya Hegde" and "Rajesh Kushal Hegde" share a token but
        # are different people. Merging them would erase one identity.
        spans = [
            candidate("Kushal Subbayya Hegde", 0, PIIType.PERSON),
            candidate("Rajesh Kushal Hegde", 40, PIIType.PERSON),
        ]
        entities, _ = EntityLinker().link(spans)
        assert len(entities) == 2

    def test_company_legal_suffix_variants_unify(self):
        # The same company before and after conversion to a public limited co.
        spans = [
            candidate("KSH International Limited", 0, PIIType.COMPANY),
            candidate("KSH International Private Limited", 40, PIIType.COMPANY),
        ]
        entities, _ = EntityLinker().link(spans)
        assert len(entities) == 1

    def test_distinct_emails_stay_distinct(self):
        spans = [
            candidate("a@x.com", 0, PIIType.EMAIL),
            candidate("b@x.com", 20, PIIType.EMAIL),
        ]
        entities, _ = EntityLinker().link(spans)
        assert len(entities) == 2


class TestCompanySuffix:
    def test_detects_legal_forms(self, settings, detect):
        found = detect(CompanySuffixDetector(settings),
                       "Nuvama Wealth Management Limited is the BRLM")
        assert "Nuvama Wealth Management Limited" in found

    def test_trust_is_a_company_not_a_person(self, settings, detect):
        found = detect(CompanySuffixDetector(settings), "DHAULAGIRI FAMILY TRUST")
        assert "DHAULAGIRI FAMILY TRUST" in found

    def test_generic_noun_phrase_rejected(self, settings, detect):
        assert detect(CompanySuffixDetector(settings), "the Company") == []
        assert detect(CompanySuffixDetector(settings), "Short Term Bank") == []
