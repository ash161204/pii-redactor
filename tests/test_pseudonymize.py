"""Pseudonym generation: determinism, consistency, shape, idempotency."""

from __future__ import annotations

import re

import pytest

from piiredact.config import load_settings
from piiredact.models import Entity, PIIType
from piiredact.pseudonymize import Pseudonymizer, is_pseudonym


def entity(entity_id, pii_type, canonical):
    return Entity(entity_id=entity_id, type=pii_type, canonical=canonical,
                  surface_forms=[canonical])


class TestDeterminism:
    def test_same_seed_same_output(self, settings):
        def generate():
            person = entity("PERSON_001", PIIType.PERSON, "Kushal Subbayya Hegde")
            Pseudonymizer(settings).assign_all([person])
            return person.replacement

        assert generate() == generate()

    def test_different_seed_different_output(self):
        results = []
        for seed in ("seed-a", "seed-b"):
            settings = load_settings(overrides={"pseudonyms": {"seed": seed}})
            person = entity("PERSON_001", PIIType.PERSON, "Kushal Subbayya Hegde")
            Pseudonymizer(settings).assign_all([person])
            results.append(person.replacement)
        assert results[0] != results[1], "seed rotation must re-key pseudonyms"

    def test_seed_fingerprint_does_not_disclose_seed(self, settings):
        fingerprint = Pseudonymizer(settings).seed_fingerprint
        assert settings.pseudonyms.seed not in fingerprint
        assert len(fingerprint) == 16


class TestConsistency:
    def test_one_entity_one_pseudonym(self, settings):
        # The whole point of linking: the same person must not become three
        # different fake people across the document.
        person = entity("PERSON_001", PIIType.PERSON, "Kushal Subbayya Hegde")
        person.surface_forms = ["Kushal Subbayya Hegde", "Kushal Hegde", "KUSHAL HEGDE"]
        Pseudonymizer(settings).assign_all([person])
        assert person.replacement

    def test_no_collisions_between_entities(self, settings):
        entities = [
            entity(f"PERSON_{i:03d}", PIIType.PERSON, f"Person Number {i}")
            for i in range(150)
        ]
        Pseudonymizer(settings).assign_all(entities)
        replacements = [e.replacement for e in entities]
        assert len(set(replacements)) == len(replacements)


class TestShapePreservation:
    def test_phone_keeps_punctuation_template(self, settings):
        phone = entity("PHONE_001", PIIType.PHONE, "+ 91 20 4505 3237")
        Pseudonymizer(settings).assign_all([phone])
        # Same shape, different digits — so downstream format validators and
        # human readers still see a plausible Indian landline.
        assert re.fullmatch(r"\+ 91 \d{2} \d{4} \d{4}", phone.replacement)
        assert phone.replacement != phone.canonical

    def test_phone_hyphenated_form_preserved(self, settings):
        phone = entity("PHONE_001", PIIType.PHONE, "022-68052182")
        Pseudonymizer(settings).assign_all([phone])
        assert re.fullmatch(r"\d{3}-\d{8}", phone.replacement)

    def test_all_caps_person_stays_all_caps(self, settings):
        person = entity("PERSON_001", PIIType.PERSON, "KUSHAL SUBBAYYA HEGDE")
        Pseudonymizer(settings).assign_all([person])
        assert person.replacement.isupper()

    def test_company_legal_form_preserved(self, settings):
        # A Family Trust must not become a Private Limited: the legal character
        # of a promoter entity is material information.
        trust = entity("COMPANY_001", PIIType.COMPANY, "Dhaulagiri Family Trust")
        Pseudonymizer(settings).assign_all([trust])
        assert trust.replacement.endswith("Family Trust")

    def test_credit_card_replacement_is_luhn_valid(self, settings):
        from piiredact.detection.financial import luhn_valid

        card = entity("CREDIT_CARD_001", PIIType.CREDIT_CARD, "4111 1111 1111 1111")
        Pseudonymizer(settings).assign_all([card])
        assert luhn_valid(re.sub(r"\D", "", card.replacement))

    def test_ip_uses_reserved_documentation_range(self, settings):
        ip = entity("IP_ADDRESS_001", PIIType.IP_ADDRESS, "192.168.1.55")
        Pseudonymizer(settings).assign_all([ip])
        # RFC 5737 TEST-NET-3: a generated value can never collide with a real
        # routable host.
        assert ip.replacement.startswith("203.0.113.")

    def test_ssn_uses_unassigned_area(self, settings):
        ssn = entity("SSN_001", PIIType.SSN, "123-45-6789")
        Pseudonymizer(settings).assign_all([ssn])
        assert 900 <= int(ssn.replacement.split("-")[0]) <= 999


class TestReferentialCoherence:
    def test_email_derived_from_linked_person(self, settings):
        person = entity("PERSON_001", PIIType.PERSON, "Sarthak Malvadkar")
        email = entity("EMAIL_001", PIIType.EMAIL,
                       "Sarthak.malvadkar@kshinterantional.com")
        Pseudonymizer(settings).assign_all([person, email])
        given, family = person.replacement.lower().split()[0], \
            person.replacement.lower().split()[-1]
        assert email.replacement == f"{given}.{family}@example.com", (
            "the fake email must belong to the fake person, or the redacted "
            "document contains a person whose name and address are unrelated"
        )

    def test_unlinked_email_still_generated(self, settings):
        email = entity("EMAIL_001", PIIType.EMAIL, "customercare@icicisecurities.com")
        Pseudonymizer(settings).assign_all([email])
        assert email.replacement.endswith("@example.com")


class TestIdempotency:
    @pytest.mark.parametrize("pii_type,value", [
        (PIIType.EMAIL, "cs.connect@kshinternational.com"),
        (PIIType.IP_ADDRESS, "10.0.0.1"),
    ])
    def test_generated_values_are_recognised_as_pseudonyms(self, settings, pii_type, value):
        item = entity("X_001", pii_type, value)
        Pseudonymizer(settings).assign_all([item])
        assert is_pseudonym(item.replacement), (
            "running the tool twice must not re-redact its own output"
        )

    def test_real_values_are_not_mistaken_for_pseudonyms(self):
        assert not is_pseudonym("cs.connect@kshinternational.com")
        assert not is_pseudonym("Kushal Subbayya Hegde")
        assert not is_pseudonym("192.168.1.1")
