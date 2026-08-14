# Ground-truth changelog

Ground truth is **versioned and frozen**. It is never silently edited when the
pipeline disagrees with it - that is how you end up fitting the evaluation to
the system instead of the other way round. Every correction is recorded here
with the evidence that justified it.

The adjudication procedure is:

1. `python scripts/build_ground_truth.py <doc> --audit` lists predictions that
   ground truth does not contain.
2. Each is checked **against the source document**, not against the pipeline's
   reasoning.
3. Genuine misses are added to `lexicon_v1.json` and logged below. Everything
   else stays out and is scored as a false positive.

---

## v1.1.0 - lexicon corrections from the first GT gap audit

The initial lexicon was assembled from the front sections of the prospectus
(General Information, Board of Directors, BRLMs, bankers, auditors). The audit
surfaced entities occurring in later sections that were genuinely missed.

**COMPANY (+15).** Group entities and customers named in the Business and
History sections: `Bharat Bijlee Limited`, `CG Power and Industrial Solutions
Limited`, `Al-Ahleia Switchgear Co`, `Kushal Electricals`, `Kushal Motors and
Electricals Private Limited`, `KSH Integrated Logistics Private Limited`,
`KSH Infra Park I / IV Private Limited`, `Waterloo Industrial Park I / VII
Private Limited`, `Maharashtra Sales Tax Department`, plus `CareEdge Research`
(the industry data provider's defined short form, which is a real commercial
counterparty rather than document vocabulary) and two audit firms whose names
appear only in the Changes in Auditors table.

**PERSON (+6).** Historical share-transfer parties from the Capital Structure
section: `Ajay Menon`, `DM Shetty`, `SA Shetty`, `Narayna B. Shetty` (note the
document's own misspelling of "Narayana", preserved deliberately - a redactor
must catch the string as written), `Kumar Tiwari` (a contraction of
`Ram Kumar Tiwari`), and `Gopal BO`, which appears in the source as
`transfer of shares to Kushal Hegde from DM Shetty and Gopal BO`. `Gopal BO` is
retained as a person despite the odd surname token because the surrounding
construction is unambiguously a list of transferors.

**ADDRESS (+12).** Address *lines* that continue across paragraph boundaries in
the DOCX and therefore never carry a PIN-code tail in their own segment:
`Bandra East, Mumbai - 400 051 Maharashtra, India`, `Koregaon Park, Pune -
411 001 Maharashtra, India`, `10th Floor, Tower 2A & 2B`, `Capital Market
Division` and others. These were a genuine annotation gap, not a detector
error, and their absence was understating ADDRESS recall.

**Rejected during adjudication** (scored as true false positives, deliberately
kept out of ground truth): `Compliance Officer`, `Depository Participant`,
`Individual Bidders`, `Anchor Investors`, `Board of Directors`,
`Executive Directors`, `Statutory Auditors`, `Basis of Allotment`,
`Bid cum Application Form` - all defined terms from the prospectus glossary;
`Air Conditioning`, `Circuit Kilometers`, `Gram Jyoti`, `Kisan Urja Suraksha` -
product and scheme names, not people; `Tanishq Showroom`,
`Sancheti Hospital Shivajinagar` - landmarks inside address strings that the
PERSON detector clipped.

---

## v1.0.0 - initial ground truth

Curated from the source document by reading and by label-anchored extraction
(`Contact Person:` values, the DIN column of the board table, `Telephone:` and
`Email:` fields). Structurally unambiguous categories (EMAIL, NATIONAL_ID) were
enumerated exhaustively and every item verified against its occurrence in the
text.

SSN, CREDIT_CARD, IP_ADDRESS and DOB were confirmed **empty** by exhaustive
pattern search. They are retained as precision-only controls: any detection in
these categories is a false positive by construction.
