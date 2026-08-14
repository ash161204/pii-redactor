# Evaluation results — `red_herring_prospectus.docx`

- Split: **all**
- Matching: **relaxed** (same type, IoU ≥ 0.5)
- Ground-truth spans: 498
- Predicted spans: 483
- Negative controls: 635
- Generated: 2026-08-13T19:12:05+00:00

## Headline metrics

| Metric | Value |
|---|---:|
| Precision (micro) | 0.9234 |
| Recall (micro) | 0.8956 |
| F1 (micro) | 0.9093 |
| Precision (macro) | 0.9432 |
| Recall (macro) | 0.9252 |
| F1 (macro) | 0.9337 |
| Accuracy (token-level) | 0.9107 |
| Character leak rate | 0.0653 |
| Negative-control FPR | 0.0016 |

## Per category

| Category | Precision | Recall | F1 | TP | FP | FN | Support |
|---|---:|---:|---:|---:|---:|---:|---:|
| ADDRESS | 0.829 | 0.791 | 0.809 | 34 | 7 | 9 | 43 |
| COMPANY | 0.891 | 0.911 | 0.901 | 164 | 20 | 16 | 180 |
| EMAIL | 1.000 | 1.000 | 1.000 | 52 | 0 | 0 | 52 |
| NATIONAL_ID | 1.000 | 1.000 | 1.000 | 8 | 0 | 0 | 8 |
| PERSON | 0.938 | 0.849 | 0.891 | 152 | 10 | 27 | 179 |
| PHONE | 1.000 | 1.000 | 1.000 | 36 | 0 | 0 | 36 |

## Entity-level recall

Distinct ground-truth values found at least once, as opposed to occurrence-level recall above. Both are reported because they answer different questions: did the system ever notice this person, versus did it catch every mention of them.

| Category | Entity recall |
|---|---:|
| ADDRESS | 0.737 |
| COMPANY | 0.882 |
| EMAIL | 1.000 |
| NATIONAL_ID | 1.000 |
| PERSON | 0.860 |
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
| ADDRESS | `MUFG Intime India Private Limited (Formerly Link Intime India Private ` |
| ADDRESS | `KSH International Limited, a public limited company incorporated under` |
| ADDRESS | `Kirtane & Pandit, LLP, Chartered Accountants 5th Floor, Gopal House Op` |
| COMPANY | `Al-Ahleia Switchgear Co` |
| COMPANY | `Emirates Transformer & Switchgear Limited` |
| COMPANY | `Georgia Transformer Corporation` |
| COMPANY | `Nidec Industrial Automation India Private Limited` |
| COMPANY | `Transformers & Rectifiers` |
| COMPANY | `and Virginia Transformer Corporation` |
| COMPANY | `Care Analytics and Advisory Private Limited` |
| COMPANY | `Independent Directors` |
| COMPANY | `Independent Directors` |
| COMPANY | `Waterloo Industrial Park IX A Private Limited` |
| COMPANY | `the Offer Escrow Collection Bank HDFC Bank Limited` |
| COMPANY | `Statutory Auditors` |
| COMPANY | `Statutory Auditors` |
| COMPANY | `ICICI Bank` |
| COMPANY | `Industrial Finance Branch` |
| PERSON | `Tanishq Showroom` |
| PERSON | `Sancheti Hospital Shivajinagar` |
| PERSON | `Listing SEBI Bhavan` |

## False-negative samples

| Category | Missed value |
|---|---|
| ADDRESS | `Gat No. 11/3, 11/4, 11/5, Village Birdewadi` |
| ADDRESS | `One World Centre` |
| ADDRESS | `C-101, Embassy 247` |
| ADDRESS | `2401 Gen Thimmayya Road, Cantonment` |
| ADDRESS | `ICICI Bank, CBG, 3rd Floor, 362, Satguru House Next to Tanishq Showroo` |
| ADDRESS | `Tara Chambers, Mumbai-Pune Road, Wakdewadi` |
| ADDRESS | `Ground Floor, Kubera Chambers Opp. Sancheti Hospital Shivajinagar, Pun` |
| ADDRESS | `SEBI Bhavan, Plot No. C4 A, 'G' Block` |
| ADDRESS | `C-101, Embassy 247` |
| COMPANY | `KSH International Limited` |
| COMPANY | `CareEdge Research` |
| COMPANY | `CareEdge Research` |
| COMPANY | `ICICI Securities Limited` |
| COMPANY | `ICICI Securities Limited` |
| COMPANY | `Trilegal` |
| COMPANY | `HDFC Bank Limited` |
| COMPANY | `Nuvama Wealth Management Limited` |
| COMPANY | `ICICI Securities Limited` |
| COMPANY | `MUFG Intime India Private Limited` |
| COMPANY | `Link Intime India Private Limited` |
| COMPANY | `Kushal Electricals` |
| COMPANY | `KSH International Limited` |
| COMPANY | `CareEdge Research` |
| COMPANY | `Kirtane & Pandit, LLP` |
| PERSON | `Rakhi Girija Shetty` |
