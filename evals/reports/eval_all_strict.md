# Evaluation results — `red_herring_prospectus.docx`

- Split: **all**
- Matching: **strict** (exact offsets and type)
- Ground-truth spans: 498
- Predicted spans: 483
- Negative controls: 635
- Generated: 2026-08-13T18:01:03+00:00

## Headline metrics

| Metric | Value |
|---|---:|
| Precision (micro) | 0.8675 |
| Recall (micro) | 0.8414 |
| F1 (micro) | 0.8542 |
| Precision (macro) | 0.9082 |
| Recall (macro) | 0.8913 |
| F1 (macro) | 0.8993 |
| Accuracy (token-level) | 0.9107 |
| Character leak rate | 0.0653 |
| Negative-control FPR | 0.0016 |

## Per category

| Category | Precision | Recall | F1 | TP | FP | FN | Support |
|---|---:|---:|---:|---:|---:|---:|---:|
| ADDRESS | 0.756 | 0.721 | 0.738 | 31 | 10 | 12 | 43 |
| COMPANY | 0.804 | 0.822 | 0.813 | 148 | 36 | 32 | 180 |
| EMAIL | 1.000 | 1.000 | 1.000 | 52 | 0 | 0 | 52 |
| NATIONAL_ID | 1.000 | 1.000 | 1.000 | 8 | 0 | 0 | 8 |
| PERSON | 0.889 | 0.804 | 0.845 | 144 | 18 | 35 | 179 |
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

| Gate | Expected | Actual |
|---|---:|---:|
| micro_recall_min | 0.85 | 0.8414 |
| ADDRESS.recall | 0.75 | 0.7209 |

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
| ADDRESS | `ICICI Securities Limited ICICI Venture House Appasaheb Marathe Marg Pr` |
| ADDRESS | `ICICI Securities Limited ICICI Venture House Appasaheb Marathe Marg Pr` |
| ADDRESS | `Nuvama Wealth Management Limited 801 - 804, Wing A, Building No 3, Ins` |
| ADDRESS | `ICICI Securities Limited ICICI Venture House, Appasaheb Marathe Marg, ` |
| ADDRESS | `MUFG Intime India Private Limited (Formerly Link Intime India Private ` |
| ADDRESS | `KSH International Limited, a public limited company incorporated under` |
| ADDRESS | `Kirtane & Pandit, LLP, Chartered Accountants 5th Floor, Gopal House Op` |
| ADDRESS | `Hingne Tare & Associates Flat No. 102, Sai Complex Shaniwar Peth, Pune` |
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
| COMPANY | `Company KSH International Limited` |
| COMPANY | `Company KSH International Limited` |
| COMPANY | `Formerly Link Intime India Private Limited` |
| COMPANY | `the Offer Escrow Collection Bank HDFC Bank Limited` |
| COMPANY | `Statutory Auditors` |

## False-negative samples

| Category | Missed value |
|---|---|
| ADDRESS | `Gat No. 11/3, 11/4, 11/5, Village Birdewadi` |
| ADDRESS | `ICICI Venture House Appasaheb Marathe Marg Prabhadevi, Mumbai - 400 02` |
| ADDRESS | `ICICI Venture House Appasaheb Marathe Marg Prabhadevi, Mumbai - 400 02` |
| ADDRESS | `One World Centre` |
| ADDRESS | `C-101, Embassy 247` |
| ADDRESS | `2401 Gen Thimmayya Road, Cantonment` |
| ADDRESS | `ICICI Bank, CBG, 3rd Floor, 362, Satguru House Next to Tanishq Showroo` |
| ADDRESS | `Tara Chambers, Mumbai-Pune Road, Wakdewadi` |
| ADDRESS | `Ground Floor, Kubera Chambers Opp. Sancheti Hospital Shivajinagar, Pun` |
| ADDRESS | `SEBI Bhavan, Plot No. C4 A, 'G' Block` |
| ADDRESS | `C-101, Embassy 247` |
| ADDRESS | `Flat No. 102, Sai Complex Shaniwar Peth, Pune - 411 030 Maharashtra, I` |
| COMPANY | `KSH International Limited` |
| COMPANY | `CareEdge Research` |
| COMPANY | `CareEdge Research` |
| COMPANY | `KSH International Limited` |
| COMPANY | `KSH International Limited` |
| COMPANY | `ICICI Securities Limited` |
| COMPANY | `ICICI Securities Limited` |
| COMPANY | `Trilegal` |
| COMPANY | `Link Intime India Private Limited` |
| COMPANY | `HDFC Bank Limited` |
| COMPANY | `Kirtane & Pandit, LLP` |
| COMPANY | `Kirtane & Pandit, LLP` |
| COMPANY | `Citibank N.A.` |
