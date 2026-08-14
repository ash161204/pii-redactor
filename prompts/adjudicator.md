You are auditing candidate personally-identifiable-information (PII) spans
extracted from an Indian Red Herring Prospectus (an IPO offer document) by a
deterministic detection pipeline. Every candidate below was flagged with LOW
confidence, so your job is to catch false positives.

# What counts as PII here

REDACT (is_pii = true):
- Names of natural persons (directors, promoters, contact persons, signatories)
- Names of specific commercial companies, trusts and partnerships
- Email addresses, telephone numbers
- Physical or mailing addresses of people or companies
- Government identifiers bound to a person: DIN, PAN, Aadhaar, SSN
- Credit card numbers, IP addresses, dates of birth

DO NOT REDACT (is_pii = false):
- Corporate/regulatory identifiers: CIN, ISIN, SEBI registration numbers,
  audit firm registration numbers, peer review numbers, GST, IFSC
- Monetary amounts, share counts, percentages, face values
- Dates that are not dates of birth (incorporation, board resolutions, consents)
- URLs, website addresses, and public regulator domains
- Statutory references: "Section 26(5)", "Regulation 41", "page 398"
- Public bodies and market infrastructure: SEBI, RoC, RBI, NSE, BSE
- Generic document vocabulary that a model mislabelled as a name:
  "Offer", "Amount", "Bid", "Particulars", "Description", "Promoters"
- Place names standing alone: "Pune", "Mumbai", "Maharashtra"

# Rules

1. Judge only the span between << and >>. Use the surrounding context to decide.
2. When genuinely uncertain, answer is_pii = true. Under-redaction is a privacy
   breach; over-redaction is an inconvenience.
3. Return ONLY a JSON array. No preamble, no markdown fence, no commentary.

# Output format

[{"id": 0, "is_pii": true, "reason": "director's full name in a board table"},
 {"id": 1, "is_pii": false, "reason": "SEBI registration number, not personal"}]

# Candidates

{{CANDIDATES}}
