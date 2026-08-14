# Ablation study — `red_herring_prospectus.docx`

Each stage is cumulative: it enables everything the stage above enabled, plus one more component. The **delta between consecutive rows is that component's measured contribution**. A component that does not move these numbers has no business being in the codebase.

| Stage | Precision | Recall | F1 | Accuracy | Leak | Neg-FPR | TP | FP | FN |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1. regex only (typical baseline) | 1.000 | 0.177 | 0.300 | 0.661 | 0.851 | 0.0000 | 88 | 0 | 410 |
| 2. + spaCy NER (person/org) | 0.873 | 0.675 | 0.761 | 0.803 | 0.422 | 0.0000 | 336 | 49 | 162 |
| 3. + deterministic company & address | 0.919 | 0.839 | 0.877 | 0.899 | 0.094 | 0.0016 | 418 | 37 | 80 |
| 4. + context-anchored (structural) | 0.923 | 0.885 | 0.904 | 0.909 | 0.070 | 0.0016 | 441 | 37 | 57 |
| 5. + alias expansion (full system) | 0.923 | 0.896 | 0.909 | 0.911 | 0.065 | 0.0016 | 446 | 37 | 52 |

## Per-category F1 by stage

| Stage | ADDRESS | COMPANY | EMAIL | NATIONAL_ID | PERSON | PHONE |
|---|---|---|---|---|---|---|
| 1. regex only (typical baseline) | 0.000 | 0.000 | 1.000 | 0.000 | 0.000 | 1.000 |
| 2. + spaCy NER (person/org) | 0.000 | 0.768 | 1.000 | 0.000 | 0.745 | 1.000 |
| 3. + deterministic company & address | 0.809 | 0.901 | 1.000 | 1.000 | 0.792 | 1.000 |
| 4. + context-anchored (structural) | 0.809 | 0.901 | 1.000 | 1.000 | 0.875 | 1.000 |
| 5. + alias expansion (full system) | 0.809 | 0.901 | 1.000 | 1.000 | 0.891 | 1.000 |

## Summary

Moving from the regex-only baseline to the full system changes precision 1.000 → 0.923, recall 0.177 → 0.896, and F1 0.300 → 0.909.
