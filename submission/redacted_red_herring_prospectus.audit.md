# Redaction audit trail — run `e9c10085ae23`

- **Source**: `red_herring_prospectus.docx`
- **SHA-256**: `707fb2db94fa243ebe2c755a20436e68…`
- **Output**: `redacted_red_herring_prospectus.docx`
- **Config fingerprint**: `e482ceb9a77c881c`
- **Pseudonym seed fingerprint**: `a4ee71dbcece7713`
- **Created**: 2026-08-14T04:40:12.367622+00:00

The config and seed fingerprints are what make this run reproducible: the same source, config and seed produce a byte-identical output document on any machine.

## Outcome

**ACCEPTED** — iteration 2: all error-severity checks passed (1163 spans, 331 entities, 0 residual leaks)

## Document

- segments: 3,844
- characters: 325,320
- table_cells: 3,074

## Detections by category

| Category | Occurrences redacted | Distinct entities |
|---|---:|---:|
| ADDRESS | 54 | 49 |
| COMPANY | 803 | 174 |
| EMAIL | 52 | 26 |
| NATIONAL_ID | 8 | 8 |
| PERSON | 210 | 56 |
| PHONE | 36 | 18 |

Categories with **no instances found**: SSN, CREDIT_CARD, DOB, IP_ADDRESS. This is a finding, not a silent gap — these categories are covered by negative-control tests in the evaluation suite, so 'found nothing' is distinguishable from 'detector is broken'.

## Iteration history

Each iteration detects, applies, then **re-reads the written document** and verifies it. A failing check emits targeted repair hints that drive the next iteration.

### Iteration 1 — failed (70.1s)

- candidates proposed: 1,080
- candidates accepted: 794
- entities linked: 333
- replacements applied: 794

| Check | Severity | Result | Detail |
|---|---|---|---|
| residual_leak | error | **FAIL** | 380 occurrence(s) of 56 surface form(s) survived |
| coverage | error | pass | 794 edit(s) planned for 794 accepted span(s) |
| structure_integrity | error | pass | segments 3844 -> 3844, table cells 3074 -> 3074 |
| pseudonym_consistency | error | pass | 1:1 entity-to-pseudonym mapping verified |
| idempotency | warning | **FAIL** | 123 span(s) detected in output that are not known pseudonyms |
| type_coverage | info | pass | no instances found for: SSN, CREDIT_CARD, DOB, IP_ADDRESS |

**Corrections applied for the next iteration:**

- force literal replacement of a leaked COMPANY surface form (2 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (10 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (5 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (3 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (35 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (1 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (8 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (151 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (2 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (12 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (3 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (2 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (1 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (1 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (3 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (13 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (1 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (1 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (1 occurrence(s))
- force literal replacement of a leaked COMPANY surface form (8 occurrence(s))
- …and 36 more

### Iteration 2 — passed (86.1s)

- candidates proposed: 1,709
- candidates accepted: 1,163
- entities linked: 331
- replacements applied: 1,163

| Check | Severity | Result | Detail |
|---|---|---|---|
| residual_leak | error | pass | no original PII surface form found in output |
| coverage | error | pass | 1163 edit(s) planned for 1163 accepted span(s) |
| structure_integrity | error | pass | segments 3844 -> 3844, table cells 3074 -> 3074 |
| pseudonym_consistency | error | pass | 1:1 entity-to-pseudonym mapping verified |
| idempotency | warning | **FAIL** | 215 span(s) detected in output that are not known pseudonyms |
| type_coverage | info | pass | no instances found for: SSN, CREDIT_CARD, DOB, IP_ADDRESS |

## Entity register

Original values are **not** recorded. Each entity is identified by a salted BLAKE2b hash, so an auditor holding the source document can confirm a specific value was handled, while the register itself discloses nothing.

| Entity | Type | Source hash | Replacement | Occurrences |
|---|---|---|---|---:|
| COMPANY_021 | COMPANY | `blake2b:2019d30a1b9ad773…` | Alpine Group | 187 |
| COMPANY_018 | COMPANY | `blake2b:1800ceb7b3cc83d7…` | Westmoor Partners | 44 |
| PERSON_003 | PERSON | `blake2b:10c86dc23398e955…` | Peter Tara Anderson | 43 |
| COMPANY_003 | COMPANY | `blake2b:4dc5643b536764a7…` | Zephyr Group | 36 |
| PERSON_005 | PERSON | `blake2b:247f0bfb1729bfab…` | Sofia Nina Doe | 29 |
| COMPANY_042 | COMPANY | `blake2b:a733d565786d708c…` | Zephyr Industries | 20 |
| COMPANY_053 | COMPANY | `blake2b:ce049363233be876…` | Contoso Ventures | 18 |
| PERSON_004 | PERSON | `blake2b:d09eeaeb95c16653…` | Victor Chen Larsen | 18 |
| PERSON_006 | PERSON | `blake2b:d73756fbf6b7bbea…` | Priya Emma Oliver | 18 |
| COMPANY_085 | COMPANY | `blake2b:7a84cdc4d1e6cc09…` | Greenfield Solutions | 15 |
| COMPANY_098 | COMPANY | `blake2b:e7718420aeccf960…` | Vantage Point Holdings | 15 |
| COMPANY_026 | COMPANY | `blake2b:419b808f8eb95fba…` | Vantage Point Enterprises | 13 |
| COMPANY_011 | COMPANY | `blake2b:9f5906ebf0aa8e0c…` | Contoso Family Trust | 12 |
| COMPANY_014 | COMPANY | `blake2b:76d39862233d9587…` | Harbourline Family Trust | 12 |
| COMPANY_080 | COMPANY | `blake2b:90559c7766a083ef…` | Tailspin Ventures | 12 |
| COMPANY_081 | COMPANY | `blake2b:4550b8aa724a8103…` | Riverbend Technologies | 12 |
| COMPANY_083 | COMPANY | `blake2b:b89f2bf144649bda…` | Oakhaven Industries | 12 |
| COMPANY_012 | COMPANY | `blake2b:3f29349205dba27d…` | Lakeshore Family Trust | 11 |
| COMPANY_013 | COMPANY | `blake2b:f709ed00b9e1ee80…` | Maplewood Family Trust | 11 |
| COMPANY_015 | COMPANY | `blake2b:b6a937ce060a31f4…` | Riverbend Family Trust | 11 |
| COMPANY_078 | COMPANY | `blake2b:43aa2f4434f9d5ce…` | Fabrikam Group | 11 |
| COMPANY_016 | COMPANY | `blake2b:082dc38b55fb6d01…` | Oakhaven Family Trust | 10 |
| COMPANY_079 | COMPANY | `blake2b:2325a9788a93c443…` | Vantage Point Solutions | 10 |
| PERSON_007 | PERSON | `blake2b:0985909501a6ceac…` | Divya Menon | 10 |
| COMPANY_093 | COMPANY | `blake2b:4426bebcb7b36a57…` | Riverbend Limited | 9 |
| COMPANY_086 | COMPANY | `blake2b:7bd2e434bc1bc263…` | Ironwood Limited | 8 |
| COMPANY_096 | COMPANY | `blake2b:c4b323ef2cc1fa58…` | Meridian Ventures | 8 |
| COMPANY_142 | COMPANY | `blake2b:c3f4c28ae6718212…` | Summit Ridge Holdings | 8 |
| COMPANY_002 | COMPANY | `blake2b:781504f54bdeea77…` | Thornhill Private Limited | 7 |
| COMPANY_010 | COMPANY | `blake2b:5c61b769dafbdf4e…` | Cascade Limited | 7 |
| COMPANY_017 | COMPANY | `blake2b:dba6303eb8458f21…` | Vantage Point Private Limited | 7 |
| COMPANY_108 | COMPANY | `blake2b:1c4090413793b720…` | Northwind Partners | 7 |
| COMPANY_008 | COMPANY | `blake2b:dbeeff9d3be055d6…` | Meridian Industries | 6 |
| COMPANY_009 | COMPANY | `blake2b:20fc65a20b1e8dd3…` | Tailspin Private Limited | 6 |
| COMPANY_025 | COMPANY | `blake2b:09b0c12d9b0dc50f…` | Oakhaven LLP | 6 |
| COMPANY_052 | COMPANY | `blake2b:27f01f46b653dff7…` | Lakeshore Private Limited | 6 |
| COMPANY_089 | COMPANY | `blake2b:2a88541691cddcf1…` | Umbercrest Limited | 6 |
| COMPANY_094 | COMPANY | `blake2b:b32baafea619628a…` | Clearpoint Limited | 6 |
| COMPANY_088 | COMPANY | `blake2b:602cc10940deccad…` | Clearpoint Solutions | 5 |
| COMPANY_097 | COMPANY | `blake2b:56c580e6ae7bc8ec…` | Vantage Point Technologies | 5 |
| EMAIL_010 | EMAIL | `blake2b:6a0ce13d3186d647…` | anjali.walsh@example.com | 5 |
| PERSON_001 | PERSON | `blake2b:1eeb5dba9477ec51…` | Omar Kulkarni | 5 |
| COMPANY_001 | COMPANY | `blake2b:ce257e81737c76d4…` | Contoso Bank | 4 |
| COMPANY_027 | COMPANY | `blake2b:a2a83170fe763a0c…` | Northgate Solutions | 4 |
| COMPANY_044 | COMPANY | `blake2b:df5113ad1580ebc9…` | Ironwood Industries | 4 |
| COMPANY_076 | COMPANY | `blake2b:530c9f2863175839…` | Kingsbridge Limited | 4 |
| COMPANY_090 | COMPANY | `blake2b:39f2b51f490969fa…` | Harbourline Private Limited | 4 |
| COMPANY_091 | COMPANY | `blake2b:14c5cfa837214ebf…` | Wingtip Private Limited | 4 |
| COMPANY_115 | COMPANY | `blake2b:55566ab048d63709…` | Lakeshore Limited | 4 |
| COMPANY_164 | COMPANY | `blake2b:729e0cf59aa8c9e5…` | Litware Enterprises | 4 |
| EMAIL_003 | EMAIL | `blake2b:7680647f2e06576f…` | divya.ingram@example.com | 4 |
| EMAIL_005 | EMAIL | `blake2b:e09a72cff4956da6…` | rahul.moreau@example.com | 4 |
| PERSON_016 | PERSON | `blake2b:368705b9d9c2ee8f…` | Pooja Dixon | 4 |
| PERSON_017 | PERSON | `blake2b:9521f2b7e885b016…` | Omar Tanaka | 4 |
| PERSON_037 | PERSON | `blake2b:03afad4fba6e1cdb…` | MEI DEEPA DUBOIS | 4 |
| PHONE_002 | PHONE | `blake2b:a1b0d270d8657ed8…` | + 91 15 7958 6534 | 4 |
| PHONE_003 | PHONE | `blake2b:cec60ab951028c04…` | +91 79 3537 8097 | 4 |
| ADDRESS_019 | ADDRESS | `blake2b:f62b2ecd9009009a…` | 584 Willow Crescent, Kirkstone - 863 439, Midcounty, India | 3 |
| COMPANY_004 | COMPANY | `blake2b:86193ab2ab6349e4…` | Alpine Private Limited | 3 |
| COMPANY_023 | COMPANY | `blake2b:ccfa6d67f85bce5e…` | Umbercrest Solutions | 3 |
| … | | | | 271 more |

## Rejected candidates (the precision story)

Values the system considered and declined, with the rule that declined them. In a Red Herring Prospectus most of these are regulatory identifiers that a naive detector would have redacted, corrupting the document without protecting anyone. Digits are masked as `#`.

| Decision | Type | Detector | Preview | Reason |
|---|---|---|---|---|
| REJECTED_OVERLAP | COMPANY | org_ner | `xxxxxx xxxx` | overlapped by repair_forced/COMPANY (conf 1.00 vs 0.80) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxx xxxxxxxxxxxxx xxxxxxx` | overlapped by company_suffix/COMPANY (conf 0.94 vs 0.80) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxxxxx xxxxxxxxx` | overlapped by repair_forced/COMPANY (conf 1.00 vs 0.62) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxx xxxxxxxxxxxxx xxxxxxx` | overlapped by company_suffix/COMPANY (conf 0.94 vs 0.80) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxxxxxxx xxxxx xxxxxxxxx xxxxxxx...` | overlapped by company_suffix/COMPANY (conf 0.94 vs 0.80) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxx xxxxxxxxxxxxx xxxxxxx xxxxxx...` | overlapped by company_suffix/COMPANY (conf 0.94 vs 0.80) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxx xxxxxxxxxxxxx xxxxxxx` | overlapped by company_suffix/COMPANY (conf 0.94 vs 0.80) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxxxx #` | overlapped by address_structural/ADDRESS (conf 0.90 vs 0.62) |
| REJECTED_OVERLAP | PERSON | person_ner | `xxxxxxx xxxxxxxxx` | overlapped by context_anchored/PERSON (conf 0.93 vs 0.87) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxxxxx xxxxxxxxx` | overlapped by repair_forced/COMPANY (conf 1.00 vs 0.62) |
| REJECTED_OVERLAP | COMPANY | company_suffix | `xxx xxxxxxxxxxxxx xxxxxxx` | overlapped by address_structural/ADDRESS (conf 0.96 vs 0.94) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxx xxxxxxxxxxxxx xxxxxxx` | overlapped by address_structural/ADDRESS (conf 0.96 vs 0.80) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxxxx #` | overlapped by address_structural/ADDRESS (conf 0.90 vs 0.62) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxx-xxxx xxxxxxxx` | overlapped by repair_forced/COMPANY (conf 1.00 vs 0.62) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxxx xxxxxxxxx xxx` | overlapped by company_suffix/COMPANY (conf 0.94 vs 0.62) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxxxxxxx xxxxxxxx` | overlapped by repair_forced/COMPANY (conf 1.00 vs 0.62) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxxxxxxx xxxxxxxx` | overlapped by repair_forced/COMPANY (conf 1.00 vs 0.62) |
| REJECTED_OVERLAP | PERSON | person_ner | `xxxxxx xxxxxxxx xxxxx` | overlapped by repair_forced/PERSON (conf 1.00 vs 0.77) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxxxxxxxxx xxxxxx xxxxx` | overlapped by company_suffix/COMPANY (conf 0.94 vs 0.80) |
| REJECTED_OVERLAP | COMPANY | org_ner | `xxxxxxx xxxxxx xxxxx` | overlapped by company_suffix/COMPANY (conf 0.94 vs 0.80) |
| REJECTED_NEGATIVE_CONTROL | PERSON | person_ner | `Schedule XIII` | inside negative control 'statutory_reference' |

Total candidates rejected in the final iteration: **546**.
