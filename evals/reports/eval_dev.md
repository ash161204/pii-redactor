# Evaluation results — `red_herring_prospectus.docx`

- Split: **dev**
- Matching: **relaxed** (same type, IoU ≥ 0.5)
- Ground-truth spans: 373
- Predicted spans: 366
- Negative controls: 444
- Generated: 2026-08-13T17:59:35+00:00

## Headline metrics

| Metric | Value |
|---|---:|
| Precision (micro) | 0.9126 |
| Recall (micro) | 0.8954 |
| F1 (micro) | 0.9039 |
| Precision (macro) | 0.9381 |
| Recall (macro) | 0.9333 |
| F1 (macro) | 0.9353 |
| Accuracy (token-level) | 0.9060 |
| Character leak rate | 0.0615 |
| Negative-control FPR | 0.0023 |

## Per category

| Category | Precision | Recall | F1 | TP | FP | FN | Support |
|---|---:|---:|---:|---:|---:|---:|---:|
| ADDRESS | 0.824 | 0.849 | 0.836 | 28 | 6 | 5 | 33 |
| COMPANY | 0.877 | 0.910 | 0.893 | 121 | 17 | 12 | 133 |
| EMAIL | 1.000 | 1.000 | 1.000 | 39 | 0 | 0 | 39 |
| NATIONAL_ID | 1.000 | 1.000 | 1.000 | 3 | 0 | 0 | 3 |
| PERSON | 0.929 | 0.842 | 0.883 | 117 | 9 | 22 | 139 |
| PHONE | 1.000 | 1.000 | 1.000 | 26 | 0 | 0 | 26 |

## Entity-level recall

Distinct ground-truth values found at least once, as opposed to occurrence-level recall above. Both are reported because they answer different questions: did the system ever notice this person, versus did it catch every mention of them.

| Category | Entity recall |
|---|---:|
| ADDRESS | 0.759 |
| COMPANY | 0.935 |
| EMAIL | 1.000 |
| NATIONAL_ID | 1.000 |
| PERSON | 0.861 |
| PHONE | 1.000 |

## Quality gates

All gates in `configs/quality_gates.yaml` passed.

## Negative-control violations

Known non-PII identifiers that were redacted. Each one is a precision failure against the assignment's explicit criterion.

| Rule | Value | Redacted as |
|---|---|---|
| non_birth_date | `July 30, 1979` | ADDRESS |

## False-positive samples

| Category | Value |
|---|---|
| ADDRESS | `Company", and "our Company", are references to KSH International Limit` |
| ADDRESS | `Corporate Office at 201, Tower 2, Montreal Business Centre, Off Pallod` |
| ADDRESS | `Nuvama Wealth Management Limited 801 - 804, Wing A, Building No 3, Ins` |
| ADDRESS | `ICICI Securities Limited ICICI Venture House, Appasaheb Marathe Marg, ` |
| ADDRESS | `KSH International Limited, a public limited company incorporated under` |
| ADDRESS | `Kirtane & Pandit, LLP, Chartered Accountants 5th Floor, Gopal House Op` |
| COMPANY | `Al-Ahleia Switchgear Co` |
| COMPANY | `Emirates Transformer & Switchgear Limited` |
| COMPANY | `Georgia Transformer Corporation` |
| COMPANY | `Nidec Industrial Automation India Private Limited` |
| COMPANY | `Transformers & Rectifiers` |
| COMPANY | `and Virginia Transformer Corporation` |
| COMPANY | `Independent Directors` |
| COMPANY | `Independent Directors` |
| COMPANY | `Waterloo Industrial Park IX A Private Limited` |
| COMPANY | `the Offer Escrow Collection Bank HDFC Bank Limited` |
| COMPANY | `ICICI Bank` |
| COMPANY | `Industrial Finance Branch` |
| COMPANY | `Corporation Finance Department Division` |
| COMPANY | `Sarthak Malvadkar Company` |
| COMPANY | `Waterloo Industrial Park IX A Private Limited` |
| PERSON | `Tanishq Showroom` |
| PERSON | `Listing SEBI Bhavan` |
| PERSON | `Kushal Electricals` |
| PERSON | `Gopal BO` |

## False-negative samples

| Category | Missed value |
|---|---|
| ADDRESS | `Gat No. 11/3, 11/4, 11/5, Village Birdewadi` |
| ADDRESS | `2401 Gen Thimmayya Road, Cantonment` |
| ADDRESS | `ICICI Bank, CBG, 3rd Floor, 362, Satguru House Next to Tanishq Showroo` |
| ADDRESS | `Tara Chambers, Mumbai-Pune Road, Wakdewadi` |
| ADDRESS | `SEBI Bhavan, Plot No. C4 A, 'G' Block` |
| COMPANY | `KSH International Limited` |
| COMPANY | `CareEdge Research` |
| COMPANY | `ICICI Securities Limited` |
| COMPANY | `ICICI Securities Limited` |
| COMPANY | `HDFC Bank Limited` |
| COMPANY | `Nuvama Wealth Management Limited` |
| COMPANY | `ICICI Securities Limited` |
| COMPANY | `Kushal Electricals` |
| COMPANY | `KSH International Limited` |
| COMPANY | `CareEdge Research` |
| COMPANY | `Kirtane & Pandit, LLP` |
| COMPANY | `Hingne Tare & Associates` |
| PERSON | `Rakhi Girija Shetty` |
| PERSON | `Ganesh Prasad` |
| PERSON | `Rakhi Girija Shetty` |
| PERSON | `Ganesh Prasad` |
| PERSON | `Kushal Subbayya Hegde` |
| PERSON | `Dinesh Hirachand Munot` |
| PERSON | `Lalit Muljibhai Sarvaiya` |
| PERSON | `Sarthak Malvadkar` |
