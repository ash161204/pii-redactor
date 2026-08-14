# Evaluation results — `red_herring_prospectus.docx`

- Split: **test**
- Matching: **relaxed** (same type, IoU ≥ 0.5)
- Ground-truth spans: 125
- Predicted spans: 117
- Negative controls: 191
- Generated: 2026-08-13T18:00:04+00:00

## Headline metrics

| Metric | Value |
|---|---:|
| Precision (micro) | 0.9573 |
| Recall (micro) | 0.8960 |
| F1 (micro) | 0.9256 |
| Precision (macro) | 0.9607 |
| Recall (macro) | 0.8983 |
| F1 (macro) | 0.9253 |
| Accuracy (token-level) | 0.9272 |
| Character leak rate | 0.0779 |
| Negative-control FPR | 0.0000 |

## Per category

| Category | Precision | Recall | F1 | TP | FP | FN | Support |
|---|---:|---:|---:|---:|---:|---:|---:|
| ADDRESS | 0.857 | 0.600 | 0.706 | 6 | 1 | 4 | 10 |
| COMPANY | 0.935 | 0.915 | 0.925 | 43 | 3 | 4 | 47 |
| EMAIL | 1.000 | 1.000 | 1.000 | 13 | 0 | 0 | 13 |
| NATIONAL_ID | 1.000 | 1.000 | 1.000 | 5 | 0 | 0 | 5 |
| PERSON | 0.972 | 0.875 | 0.921 | 35 | 1 | 5 | 40 |
| PHONE | 1.000 | 1.000 | 1.000 | 10 | 0 | 0 | 10 |

## Entity-level recall

Distinct ground-truth values found at least once, as opposed to occurrence-level recall above. Both are reported because they answer different questions: did the system ever notice this person, versus did it catch every mention of them.

| Category | Entity recall |
|---|---:|
| ADDRESS | 0.667 |
| COMPANY | 0.789 |
| EMAIL | 1.000 |
| NATIONAL_ID | 1.000 |
| PERSON | 0.880 |
| PHONE | 1.000 |

## Quality gates

All gates in `configs/quality_gates.yaml` passed.

## False-positive samples

| Category | Value |
|---|---|
| ADDRESS | `MUFG Intime India Private Limited (Formerly Link Intime India Private ` |
| COMPANY | `Care Analytics and Advisory Private Limited` |
| COMPANY | `Statutory Auditors` |
| COMPANY | `Statutory Auditors` |
| PERSON | `Sancheti Hospital Shivajinagar` |

## False-negative samples

| Category | Missed value |
|---|---|
| ADDRESS | `One World Centre` |
| ADDRESS | `C-101, Embassy 247` |
| ADDRESS | `Ground Floor, Kubera Chambers Opp. Sancheti Hospital Shivajinagar, Pun` |
| ADDRESS | `C-101, Embassy 247` |
| COMPANY | `CareEdge Research` |
| COMPANY | `Trilegal` |
| COMPANY | `MUFG Intime India Private Limited` |
| COMPANY | `Link Intime India Private Limited` |
| PERSON | `Rakhi Girija Shetty` |
| PERSON | `Rakhi Girija Shetty` |
| PERSON | `Narayana B. Shetty` |
| PERSON | `Lalit Muljibhai Sarvaiya` |
| PERSON | `Rakhi Girija Shetty` |
