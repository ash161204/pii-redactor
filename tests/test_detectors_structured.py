"""Structured-identifier detectors: email, phone, card, IP, SSN, national ID.

These are the categories with a checksum or a formal grammar, so they are
tested as pure functions with exact expectations. Every positive case marked
"from the source document" is a literal string taken from the supplied Red
Herring Prospectus — these are regression tests against real data, not
invented examples.
"""

from __future__ import annotations

import pytest

from piiredact.detection.financial import CreditCardDetector, iin_brand, luhn_valid
from piiredact.detection.identity import DOBDetector, NationalIdDetector, SSNDetector
from piiredact.detection.network import EmailDetector, IPAddressDetector
from piiredact.detection.phone import PhoneDetector


class TestEmail:
    @pytest.mark.parametrize("text,expected", [
        # All from the source document. Each defeats a common shortcut.
        ("Email: cs.connect@kshinternational.com", ["cs.connect@kshinternational.com"]),
        # Misspelled domain: a known-good-domain allowlist would miss this.
        ("E-mail: Sarthak.malvadkar@kshinterantional.com",
         ["Sarthak.malvadkar@kshinterantional.com"]),
        # Leading capital in the local part.
        ("Email: Ipocmg@icicibank.com", ["Ipocmg@icicibank.com"]),
        # Digit in the local part.
        ("pravin.teli2@hdfcbank.com", ["pravin.teli2@hdfcbank.com"]),
        # Multi-level TLD.
        ("rm6.ifbpune@sbi.co.in", ["rm6.ifbpune@sbi.co.in"]),
    ])
    def test_positives(self, settings, detect, text, expected):
        assert detect(EmailDetector(settings), text) == expected

    def test_multiple_emails_are_separate_candidates(self, settings, detect):
        # One cell in the source lists five bankers' addresses. Each must be a
        # distinct candidate, or all five collapse into one pseudonym and the
        # document loses the fact that there are five different people.
        text = ("Email: siddharth.jadhav@hdfcbank.com, sachin.gawade@hdfcbank.com "
                "eric.bacha@hdfcbank.com, tushar.gavankar@hdfcbank.com, and "
                "pravin.teli2@hdfcbank.com")
        assert len(detect(EmailDetector(settings), text)) == 5

    @pytest.mark.parametrize("text", [
        "www.sebi.gov.in/sebiweb/other/OtherAction.do?doRecognisedFpi=yes&intmId=34",
        "https://siportal.sebi.gov.in",
        "www.kshinternational.com",
        "See section 26@ of the Act",  # stray @ with no domain
    ])
    def test_urls_are_not_emails(self, settings, detect, text):
        assert detect(EmailDetector(settings), text) == []

    def test_trailing_punctuation_trimmed(self, settings, detect):
        assert detect(EmailDetector(settings), "(ipo@trilegal.com).") == ["ipo@trilegal.com"]


class TestPhone:
    @pytest.mark.parametrize("text,expected", [
        # The five formatting families present in the source document.
        ("Telephone: + 91 20 4505 3237", "+ 91 20 4505 3237"),
        ("Telephone: +91 22 40094400", "+91 22 40094400"),
        ("Telephone: 022-68052182", "022-68052182"),
        ("Telephone: +91-20-26234000", "+91-20-26234000"),
        ("Telephone: + 91 91586 40360", "+ 91 91586 40360"),
    ])
    def test_format_families(self, settings, detect, text, expected):
        found = detect(PhoneDetector(settings), text)
        assert expected in found, f"{expected!r} not in {found!r}"

    @pytest.mark.parametrize("text", [
        # The precision traps: a permissive phone regex corrupts financial data.
        "80,000,000 Equity Shares of face value of Rs 5 each",
        "aggregating up to Rs 4,200.00 million",
        "CIN: U28129PN1979PLC141032",
        "SEBI registration no.: INM000013004",
        "26,704,570 shares",
    ])
    def test_financial_figures_are_not_phones(self, settings, detect, text):
        assert detect(PhoneDetector(settings), text) == []


class TestCreditCard:
    def test_luhn(self):
        assert luhn_valid("4111111111111111")
        assert luhn_valid("5500000000000004")
        assert not luhn_valid("4111111111111112")

    def test_iin_brand(self):
        assert iin_brand("4111111111111111") == "Visa"
        assert iin_brand("378282246310005") == "AmEx"
        assert iin_brand("5500000000000004") == "Mastercard"
        # Luhn-valid but no issued IIN range: must not be claimed.
        assert iin_brand("9999999999999995") is None

    def test_detects_real_card(self, settings, detect):
        found = detect(CreditCardDetector(settings), "Card number: 4111 1111 1111 1111")
        assert found == ["4111 1111 1111 1111"]

    @pytest.mark.parametrize("text", [
        "56,818,200 Equity Shares of face value of Rs 5 each",
        "284,091,000",
        "U28129PN1979PLC141032",
        "Telephone: +91 22 30752929, +91 22 30752928 and +91 22 30752914",
    ])
    def test_no_false_positives_on_financial_data(self, settings, detect, text):
        assert detect(CreditCardDetector(settings), text) == []


class TestIPAddress:
    def test_detects_valid_ipv4(self, settings, detect):
        assert detect(IPAddressDetector(settings), "Server at 192.168.1.55 logged") \
            == ["192.168.1.55"]

    @pytest.mark.parametrize("text", [
        "S. no. 245/ 104, Pushpakamal",   # survey number
        "spaCy version 3.8.15 was used",  # version string
        "999.999.999.999",                # not a valid address
        "11/3, 11/4 and 11/5 Village Birdewadi",
        "01.2.3.4",                        # leading zeros
    ])
    def test_no_false_positives(self, settings, detect, text):
        assert detect(IPAddressDetector(settings), text) == []


class TestSSN:
    def test_hyphenated_form(self, settings, detect):
        assert detect(SSNDetector(settings), "SSN: 123-45-6789") == ["123-45-6789"]

    def test_invalid_area_rejected(self, settings, detect):
        assert detect(SSNDetector(settings), "SSN: 666-45-6789") == []
        assert detect(SSNDetector(settings), "SSN: 000-45-6789") == []

    def test_compact_form_requires_context(self, settings, detect):
        # Without context, a bare 9-digit run is far more likely to be a share
        # count than an SSN — which is why the document's many digit runs do
        # not trigger this detector.
        assert detect(SSNDetector(settings), "Reference 123456789 was filed") == []
        assert detect(SSNDetector(settings), "Social Security 123456789") == ["123456789"]

    @pytest.mark.parametrize("text", [
        "CIN: U28129PN1979PLC141032",
        "Firm registration number: 105215W/ W100057",
        "Peer review number: 014680",
    ])
    def test_registry_identifiers_are_not_ssns(self, settings, detect, text):
        assert detect(SSNDetector(settings), text) == []


class TestNationalId:
    def test_labelled_din(self, settings, detect):
        assert detect(NationalIdDetector(settings), "DIN: 00135070") == ["00135070"]

    def test_din_in_table_column(self, settings, detect):
        # The board table gives the DIN its own cell with no label; the
        # structure is the anchor.
        assert detect(NationalIdDetector(settings), "00135070", kind="table_cell") \
            == ["00135070"]

    def test_pan(self, settings, detect):
        assert detect(NationalIdDetector(settings), "PAN ABCDE1234F") == ["ABCDE1234F"]

    def test_aadhaar_requires_valid_checksum(self, settings, detect):
        # Verhoeff-invalid values must not be claimed.
        assert detect(NationalIdDetector(settings), "2345 6789 0123") == []

    def test_bare_eight_digits_in_prose_not_claimed(self, settings, detect):
        assert detect(NationalIdDetector(settings),
                      "The company allotted 26704570 shares") == []


class TestDOB:
    def test_requires_context(self, settings, detect):
        # ~40 dates in the source document, none of them births.
        assert detect(DOBDetector(settings), "Dated December 10, 2025") == []
        assert detect(DOBDetector(settings),
                      "a resolution dated May 6, 2025 passed by our Board") == []

    def test_detects_labelled_dob(self, settings, detect):
        assert detect(DOBDetector(settings), "Date of Birth: January 15, 1970") \
            == ["January 15, 1970"]

    def test_detects_iso_dob(self, settings, detect):
        assert detect(DOBDetector(settings), "DOB 1970-01-15") == ["1970-01-15"]
