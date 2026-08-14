# PROJECT_IDEA

A technical proposal for the PII redaction system in this repository: what it
does, why it is built this way, what it trades away, and where it breaks.

---

## 1. What the project does

It takes a document containing personal data and returns the same document with
that data replaced by consistent, realistic, deterministic pseudonyms — with the
formatting, tables and structure intact — and then **verifies its own output by
re-reading it**, correcting itself if verification fails.

Three artifacts accompany every run:

- the redacted document,
- a **manifest** recording what was produced, what was checked, what failed,
  what was corrected and why the result was accepted,
- an **audit trail** listing, in human-readable form, both what was redacted and
  what was deliberately *not* redacted, with the rule responsible.

None of these contains the original PII. Entities appear as salted hashes.

## 2. The problem, and why it matters

Redaction sits in an awkward place: it is easy to do approximately and very
hard to do correctly, and the failure is silent in both directions.

**Under-redaction is a breach.** A prospectus contains directors' residential
addresses, personal mobile numbers and government identifiers. One surviving
surname in one table cell can re-identify a person the rest of the document
carefully anonymised. Nothing in a redacted file announces that it is
incomplete — it looks finished.

**Over-redaction destroys the document.** This is the failure that gets
underrated. A Red Herring Prospectus is *made of* identifiers: CINs, ISINs,
SEBI registration numbers, share counts, monetary figures, statutory
references. A tool that redacts `56,818,200 Equity Shares` has corrupted the
financial substance of an offer document. The result is not "slightly
over-cautious"; it is wrong, and a human has to check every change to find out.

**Unverifiable claims are the third failure.** "My script is 95% accurate" is
not a measurement. Without ground truth, a matching protocol and a reproducible
harness, an accuracy figure is a guess with a decimal point.

The system is designed against all three.

## 3. Why not a basic LLM pipeline

The obvious modern approach is `document → prompt → LLM → redacted text`. It is
the wrong tool here, for reasons specific to this problem rather than
general LLM scepticism:

- **Privacy.** The input *is* the sensitive data. Streaming a document full of
  home addresses to a third-party API to have it rewritten is the exact
  disclosure the tool exists to prevent.
- **Reproducibility.** A redaction must be repeatable. Same input, same seed,
  byte-identical output — otherwise you cannot diff two runs, cannot regression-
  test, and cannot trust any evaluation number, because the number moves when
  nothing changed.
- **Verifiability.** An LLM that rewrites a document gives you no span
  information, so you cannot compute precision or recall at all. You can only
  eyeball the output.
- **Fidelity.** Asking a model to reproduce a 370,000-character document with
  76 tables, changing only some substrings, invites omission and paraphrase.
  The failure mode is a document that *looks* right.
- **Cost and latency**, at document scale, for a task where deterministic code
  reaches F1 0.91.

The LLM is therefore placed where it adds value without owning the outcome: as
an **optional adjudicator** on spans the deterministic stack already flagged as
low-confidence, which may only *reject*, never introduce. It is disabled by
default and fails open. The recall floor is set entirely by deterministic code
and cannot be lowered by a model failure, a timeout or an outage.

## 4. Architecture

```
                    ┌─────────────────────────────────────────┐
   document ──────▶ │ INGESTION                               │
                    │  canonical text (one coordinate system) │
                    │  segment model + run map                │
                    └──────────────────┬──────────────────────┘
                                       ▼
                    ┌─────────────────────────────────────────┐
                    │ DETECTION — 11 independent strategies   │
                    │  regex + checksum + library validation  │
                    │  statistical NER                        │
                    │  structural / context-anchored          │
                    │  → Candidate(span, type, confidence,    │
                    │              detector, evidence)        │
                    └──────────────────┬──────────────────────┘
                                       ▼
                    ┌─────────────────────────────────────────┐
                    │ NEGATIVE-CONTROL VETO                   │
                    │  CIN, SEBI reg, money, URLs, statutes   │
                    │  + the document's own glossary          │
                    │  + operator allowlist                   │
                    └──────────────────┬──────────────────────┘
                                       ▼
                    ┌─────────────────────────────────────────┐
                    │ SPAN RESOLUTION                         │
                    │  interval graph → one winner per region │
                    │  checksum-validated outranks statistical│
                    └──────────────────┬──────────────────────┘
                                       ▼
                    ┌─────────────────────────────────────────┐
                    │ ENTITY LINKING → ALIAS EXPANSION (pass 2)│
                    │  surface forms → referents              │
                    │  confirmed entities → derived aliases   │
                    │  (re-resolved under the same policy)    │
                    └──────────────────┬──────────────────────┘
                                       ▼
                    ┌─────────────────────────────────────────┐
                    │ PSEUDONYMISATION                        │
                    │  HMAC(seed, entity) → deterministic fake│
                    │  format-preserving, referentially       │
                    │  coherent, reserved ranges, idempotent  │
                    └──────────────────┬──────────────────────┘
                                       ▼
                    ┌─────────────────────────────────────────┐
                    │ APPLY — run-level DOCX edit             │
                    │  spans projected onto Word runs         │
                    └──────────────────┬──────────────────────┘
                                       ▼
                    ┌─────────────────────────────────────────┐
                    │ VERIFY — re-ingest the WRITTEN file     │
   ┌─── repair ◀────│  6 checks, graded error/warning/info    │
   │                └──────────────────┬──────────────────────┘
   │                                   ▼
   │                        errors? ──yes──▶ repair hints ──┐
   │                           │ no                          │
   │                           ▼                             │
   └───────────────────  ACCEPT + manifest        stopping criteria
```

Each stage is a separate module with a typed contract. Nothing mutates the
document until resolution has run, which is what makes conflict resolution
possible at all — a sequential find-and-replace-per-detector design destroys
the information needed to reconcile disagreements.

### Why the intermediate representation matters

The canonical text (`ingestion/base.py::canonicalize`) is the single most
load-bearing decision in the system. The source's PDF-derived text contains
non-breaking spaces, doubled spaces, en-dashes and soft hyphens. If ground truth
is annotated on one rendering and predictions produced on another, the matcher
misaligns and **every metric it reports is wrong, usually optimistically**.

So: one normaliser, applied once at ingestion, shared by ground truth and
predictions. Offsets are then guaranteed comparable. The run map preserves the
path back to the physical Word runs so the original file can still be edited in
place.

## 5. Why this beats the naive approach — measured

`make ablate` produces this from real runs:

| Stage | P | R | F1 | Character leak |
|---|---:|---:|---:|---:|
| regex only | 1.000 | 0.177 | 0.300 | 0.851 |
| + spaCy NER | 0.873 | 0.675 | 0.761 | 0.422 |
| + deterministic company & address | 0.919 | 0.839 | 0.877 | 0.094 |
| + context-anchored | 0.923 | 0.885 | 0.904 | 0.070 |
| + alias expansion | 0.923 | 0.896 | 0.909 | 0.065 |

The regex-only baseline — the likely shape of a straightforward submission —
leaks **85% of the PII characters**. Adding NER halves that while costing 13
points of precision, which is the whole argument for gating: the statistical
component is valuable *and* cannot be trusted unsupervised.

Two ablation results are worth dwelling on. The jump from stage 2 to stage 3
(recall 0.675 → 0.839, leak 0.422 → 0.094) comes from **deterministic**
detectors, not from a better model. The jump from 3 to 4 (recall 0.839 → 0.885)
comes from reading the document's *structure* rather than its semantics. On this
document class, engineering beats modelling.

## 6. How the evaluation-first approach works

Evaluation was built **before** the pipeline was tuned, and it drove the
architecture rather than reporting on it. Three concrete instances:

1. Measuring spaCy's raw `PERSON` output (`Offer` ×118, `Amount` ×38) produced
   the domain stoplist and the decision to gate NER rather than trust it.
2. The first evaluation showed `COMPANY` precision collapsing on **defined
   terms**, which produced the glossary harvester — a component that would never
   have been imagined without the measurement.
3. Auditing detections against ground truth revealed that DINs were being left
   intact beside pseudonymised names, a re-identification hole. That produced
   the `NATIONAL_ID` category.

### Ground truth without annotating 370,000 characters

Humans are unreliable at *finding* and reliable at *judging*, so ground truth is
built by **curated-lexicon projection**: a human-verified inventory of distinct
PII values, projected onto the document by exact longest-first string matching.

The critical property is **independence**. The builder imports no detector, no
confidence model, no glossary harvester and no span merger. The only shared code
is the canonical normaliser — which it *must* share, or the coordinate systems
diverge.

Its limitation is stated rather than hidden: projection can only find surface
forms in the lexicon, so ground-truth recall is bounded by lexicon completeness.
Two mitigations: `make gt-audit` lists predictions absent from ground truth for
human adjudication (a **report**, never an auto-merge — auto-merging would make
the system grade itself), and corrections are logged in
`evals/ground_truth/CHANGELOG.md` with the evidence. The negative-control set is
built independently and exhaustively by pattern, so *precision* measurement does
not depend on the lexicon at all.

### Dev/test split

Segments are assigned dev/test 70/30 by a hash of their id — deterministic,
content-addressed, stable across runs, immune to reordering. Thresholds were
tuned against `dev`; `test` is reported once. The gap between "scores 0.90" and
"scores 0.90 on data it was not tuned on" is the entire credibility of the
number.

### Metrics, and why each exists

| Metric | Why |
|---|---|
| Precision / recall / F1, per type + micro + macro | The assignment's criteria. Per-type because an aggregate hides a broken category; micro weights by occurrence; macro weights categories equally. |
| Accuracy (token-level) | Explicitly requested. Defined as token classification accuracy, and reported with the caveat that it is dominated by the non-PII class. |
| **Character leak rate** | The compliance metric. Span recall says "did you find the entity"; this says "how much identifying material survived". A clipped address scores a relaxed true positive and still leaks its house number — only this shows it. |
| **Negative-control FPR** | Direct measurement of "did you avoid redacting non-PII", against 635 controls built by a pattern set the pipeline never sees. |
| Entity-level recall | "Did it ever notice this person" vs "did it catch every mention". A system can be perfect on the first and still leak. |

Both `strict` (exact offsets) and `relaxed` (IoU ≥ 0.5) matching are always
reported. Publishing only relaxed flatters the result; tuning against strict
overfits span boundaries to one document. Rule: tune on relaxed, publish both.

### Quality gates as a regression barrier

`configs/quality_gates.yaml` declares minimum acceptable metrics; `make eval`
exits non-zero on breach and CI runs it on every push. Without a gate, an
evaluation suite is decoration — it tells you a number changed but nothing stops
the change landing.

Two refinements came from using it. Per-type ratio gates are skipped below 20
supporting examples, because gating a ratio computed from five spans measures
sampling noise. And the original `character_leak_rate_max: 0.0` conflated
detection-level leak (recall in characters, never 0 in practice) with
artifact-level residual leak (which genuinely must be 0). They are now
separated, and the honest claim is: *we do not guarantee that 100% of PII is
detected; we guarantee that 100% of what is detected is removed from the
artifact* — with both measured independently.

## 7. How the iterative loop works

```
detect → resolve → link → pseudonymise → apply → RE-INGEST → verify
                                                                │
                          ┌──── repair hints ◀── failed ────────┤
                          │                                     │
                          └──▶ next iteration            passed ─▶ ACCEPT
```

**Re-ingestion is the point.** Validating the in-memory plan would miss exactly
the failures most likely to occur: offset projection onto Word runs, cross-run
spans, table traversal. A plan can be perfect while the writer silently drops an
edit in a merged cell. Only reading the artifact back catches that.

Observed on the final run:

```
Iteration 1: 793 spans applied → 377 occurrences of 56 surface forms survived
             → residual_leak FAILS → 56 targeted repairs planned
Iteration 2: 1,163 spans applied → 0 residual leaks → ACCEPTED
```

### How failures are detected

Six checks, graded. `error` blocks acceptance; `warning` is recorded and may be
accepted per config; `info` is a finding.

`residual_leak` searches the output for every surface form of every entity that
was redacted, with word boundaries. `coverage` catches accepted spans that
produced no edit. `structure_integrity` compares segment and table counts.
`pseudonym_consistency` enforces a 1:1 entity↔pseudonym mapping and checks no
pseudonym collides with a real value. `idempotency` re-runs detection on the
output and expects to find only known pseudonyms. `type_coverage` reports
categories with zero detections — because "we found no SSNs" and "our SSN
detector is broken" look identical from outside, and the difference is what the
negative-control tests establish.

### How it decides to retry, correct or accept

Repairs are **targeted**, driven by machine-readable hints from the failing
check, not a blunt "lower all thresholds". The dominant hint names an exact
leaked string, which is why the loop converges — it is not asking the detectors
to get luckier.

Each iteration re-applies to the **pristine source**, never to the previous
output. Editing an edited document would compound offset drift and risk
redacting the pseudonyms produced last round.

Four stopping criteria, any of which terminates:

1. All error-severity checks pass → **accept**, with the reason recorded.
2. No actionable repair hint remains → stop rather than spin.
3. Leak count did not improve → stop; repeating an unproductive iteration is
   waste. Some leaks are structurally unfixable (PII inside an embedded image).
4. `max_iterations` reached → stop, report the residue, do not claim success.

Every iteration is written to the manifest, so the final artifact answers what
was produced, what was checked, what failed, what was corrected and why the
output was accepted — without re-running anything.

## 8. How source grounding is maintained

Every accepted redaction traces to a specific span in a specific segment,
produced by a named detector with recorded evidence:

```json
{ "segment_id": "t12_r3c0p0", "start": 0, "end": 21, "type": "PERSON",
  "detector": "context_anchored", "confidence": 0.94,
  "evidence": "first cell of a row containing a DIN (director table)" }
```

There is no free-text generation anywhere in the pipeline. The system can only
*replace a span it located*, so an unsupported redaction is structurally
impossible — the analogue of hallucination here would be inventing a span, and
a span is an offset pair validated against the segment text at construction.

Grounding runs the other way too: the audit trail records rejections with the
rule that fired, so "we did not redact the CIN" is evidence rather than an
absence.

## 9. What makes it stand out

1. **It verifies its own output** by re-reading the artifact, and corrects
   itself. Iteration 1 was wrong; the system knew.
2. **The evaluation is reproducible and independent** — versioned ground truth,
   dev/test split, both matching regimes, a judge sharing no logic with the
   generator.
3. **The ablation proves every layer earns its place** with measured deltas,
   including the uncomfortable one (NER costs 13 points of precision).
4. **The glossary harvester** turns a per-document stoplist problem into a
   general mechanism, by reading the structure the document class is legally
   required to have.
5. **Precision is treated as a first-class objective**, with 635 negative
   controls, a stated policy, a veto layer and an inspectable rejection log.
6. **Quality gates make the evaluation load-bearing** rather than decorative.
7. **Pseudonymisation preserves analytical value** — one entity, one pseudonym,
   shape preserved, referentially coherent, idempotent.
8. **Two of the numbers in this document embarrass an earlier version of it.**
   The gate conflation and the tuning-on-test risk were found by the process and
   are documented rather than quietly fixed.

## 10. Key design trade-offs

| Decision | Gained | Given up |
|---|---|---|
| Deterministic core, LLM optional | Reproducibility, privacy, verifiable metrics | Recall on genuinely novel entity forms |
| DOB requires an explicit anchor | Zero false positives on ~40 dates | Unlabelled DOBs are missed |
| Longest span wins conflicts | Whole addresses redacted, not fragments | Occasional over-extension into adjacent text |
| Bare-token aliases off | ~5 points of `PERSON` precision | Bare surnames survive |
| Corporate addresses redacted | Conservative, matches the brief | Less readable output |
| Lexicon-projected ground truth | Feasible, reproducible, independent | GT recall bounded by lexicon completeness |
| Re-ingest to verify | Catches real writer bugs | Roughly doubles runtime |
| Per-paragraph NER chunking | Entity boundaries never split | No cross-paragraph coreference |

## 11. Limitations

- **No OCR.** PII inside embedded images is not detected. The document contains
  logos; a scanned annexure would pass through untouched.
- **No cross-paragraph coreference.** "He" referring to a director in the next
  sentence is not resolved.
- **English-only NER.** A Devanagari name in running text would rely on the
  structural detectors alone.
- **Ground-truth recall is bounded** by lexicon completeness (see §6).
- **Address boundaries are heuristic.** Left-edge over-extension is the largest
  remaining precision cost.
- **Single-document scope.** No cross-document entity resolution, so the same
  person in two files gets two pseudonyms unless the seed and canonical form
  coincide.
- **`en_core_web_sm` is the small model.** `md`/`lg` would likely lift `PERSON`
  recall at a memory cost; not benchmarked here.
- **The distributed source was a Markdown conversion**, so the `.docx` is
  reconstructed. Real-world DOCX pathologies (nested tables, text boxes,
  tracked changes) are handled defensively but not exercised by this fixture.

## 12. Future improvements

**Highest value first.**

1. **Active-learning adjudication UI.** A small review surface over
   low-confidence spans; each decision extends the lexicon and the golden set.
   The `--audit` report is the batch precursor.
2. **Cross-paragraph coreference** for pronouns and role references, the largest
   remaining `PERSON` recall gap.
3. **OCR for embedded images**, closing the documented blind spot.
4. **Learned span-boundary correction** for `ADDRESS`, trained on the ground
   truth already collected — the clearest case for a model, in the one place
   rules genuinely struggle.
5. **Cross-document entity registry** so a person keeps one pseudonym across a
   corpus, which is what a real DLP deployment needs.
6. **Per-document calibration**: harvest the glossary, sample, estimate
   category priors, adjust thresholds — generalising the mechanism that already
   works for defined terms.
7. **Streaming ingestion** for documents beyond memory. Currently segments are
   held in memory; the architecture permits streaming since detection is
   segment-local.
8. **Differential-privacy-aware pseudonyms**, where the mapping itself is
   provably non-invertible without the seed.
