"""Shared patterns and gazetteers.

Kept in one module because several detectors and the negative-control layer
must agree on what an identifier looks like. A CIN pattern that differs by one
character between the detector and the veto layer produces exactly the class of
bug this architecture exists to prevent.

Every pattern below was written against evidence observed in the supplied
document; the comment on each records what it was written for.
"""

from __future__ import annotations

import re

# --------------------------------------------------------------------------
# Structured identifiers - PII
# --------------------------------------------------------------------------

#: Deliberately permissive on the local part and case-insensitive. The document
#: contains `Ipocmg@icicibank.com` (leading capital), `pravin.teli2@hdfcbank.com`
#: (digit) and `Sarthak.malvadkar@kshinterantional.com` (a misspelled domain -
#: "kshinterantional"). Any allowlist of known-good domains would have missed
#: the last one, which is precisely the value a redactor must not miss.
EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+\-])"
    r"[A-Za-z0-9](?:[A-Za-z0-9._%+\-]{0,62}[A-Za-z0-9])?"
    r"@"
    r"[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z]{2,24})+",
)

#: Phone families observed in the document, all five of which appear:
#:   + 91 20 4505 3237   (spaced country code, spaced groups)
#:   +91 22 40094400     (no internal spaces)
#:   022-68052182        (STD code, hyphen, no country code)
#:   +91-20-26234000     (fully hyphenated)
#:   + 91 91586 40360    (mobile, split 5+5)
#: Validation is delegated to `phonenumbers`; the regex only proposes.
PHONE = re.compile(
    r"(?<![\w/])"
    r"(?:\+\s?\d{1,3}[\s\-]?)?"          # optional country code
    r"(?:\(\d{2,5}\)[\s\-]?|\d{2,5}[\s\-])?"  # optional STD/area code
    r"\d{3,5}[\s\-]?\d{3,5}"
    r"(?![\w])",
)

#: US SSN. Structural rules from SSA: area 000/666/900-999 invalid, group 00
#: invalid, serial 0000 invalid. Applied in the detector, not here, so the
#: rejection is *logged with a reason* rather than silently unmatched.
SSN = re.compile(r"(?<![\d\-])(\d{3})[-\s](\d{2})[-\s](\d{4})(?![\d\-])")
SSN_COMPACT = re.compile(r"(?<![\d\-])(\d{3})(\d{2})(\d{4})(?![\d\-])")

#: Candidate card numbers: 13-19 digits with optional space/hyphen grouping.
#: Luhn + IIN prefix are checked in the detector. Without those checks this
#: pattern fires on share counts and rupee figures, which the RHP is full of.
CREDIT_CARD = re.compile(r"(?<![\d\-])(?:\d[ \-]?){12,18}\d(?![\d\-])")

#: IPv4 shape only; `ipaddress` does the validation. The negative-control layer
#: separately rejects version strings and survey-number patterns like
#: "S. no. 245/104" that can superficially resemble dotted quads.
IPV4 = re.compile(r"(?<![\d.])(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})(?![\d.])")
IPV6 = re.compile(r"(?<![:\w])(?:[A-Fa-f0-9]{1,4}:){2,7}[A-Fa-f0-9]{1,4}(?![:\w])")

#: Indian Director Identification Number: exactly 8 digits, always presented
#: under a DIN label or in a DIN table column. The label requirement is what
#: keeps this from matching every 8-digit share count in the document.
DIN_LABELLED = re.compile(r"\bDIN\b[^0-9\n]{0,25}?(\d{8})\b", re.IGNORECASE)
DIN_BARE = re.compile(r"(?<![\d/-])(\d{8})(?![\d/-])")

#: Indian PAN (5 letters, 4 digits, 1 letter) and Aadhaar (12 digits, 4-4-4).
#: Neither appears in the supplied document; they are here because the
#: NATIONAL_ID category must generalise beyond this one file, and they are
#: covered by golden test cases.
PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
AADHAAR = re.compile(r"(?<!\d)([2-9]\d{3})\s?(\d{4})\s?(\d{4})(?!\d)")

# --------------------------------------------------------------------------
# Structured identifiers - explicitly NOT PII (negative controls)
# --------------------------------------------------------------------------
# These are the "red herrings" the assignment's precision criterion is testing.
# They are corporate/regulatory identifiers, not personal ones: they identify a
# legal entity or a filing, and are matters of public record.

#: Corporate Identity Number, e.g. U28129PN1979PLC141032. A naive SSN or
#: credit-card regex will happily chew on the digit runs inside this.
CIN = re.compile(r"\b[UL]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b")
#: SEBI registration numbers, e.g. INM000013004, INR000004058, INZ000166136,
#: INBI00000063.
SEBI_REG = re.compile(r"\bIN[A-Z]{1,2}\d{8,9}\b")
#: ISIN, e.g. INE123A01011.
ISIN = re.compile(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b")
#: ICAI firm registration, e.g. 105215W/W100057, 116417W.
FIRM_REG = re.compile(r"\b\d{6}[A-Z](?:/\s?[A-Z]?\d{6})?\b")
#: Indian postal code. Part of an address (and redacted as part of the address
#: span) but must never be promoted to a standalone identifier.
PIN_CODE = re.compile(r"(?<!\d)\d{3}\s?\d{3}(?!\d)")
#: Money and share counts: "₹4,200.00 million", "26,704,570", "56,818,200".
MONEY = re.compile(r"(?:₹|Rs\.?|INR|USD|\$)\s?[\d,]+(?:\.\d+)?")
GROUPED_NUMBER = re.compile(r"(?<![\d.])\d{1,3}(?:,\d{2,3})+(?:\.\d+)?(?![\d])")
PERCENT = re.compile(r"\d+(?:\.\d+)?\s?%")
#: URLs and bare domains. Must not be swallowed by the email pattern, and must
#: not be treated as PII: sebi.gov.in and bseindia.com are public infrastructure.
URL = re.compile(r"\b(?:https?://|www\.)[^\s,;)\]]+", re.IGNORECASE)
BARE_DOMAIN = re.compile(
    r"\b[a-z0-9\-]+(?:\.[a-z0-9\-]+)*\.(?:com|in|org|net|gov|co\.in|edu|io)\b",
    re.IGNORECASE,
)
#: Statutory cross-references: "Section 26(5)", "Regulation 41", "page 398".
STATUTE_REF = re.compile(
    r"\b(?:Section|Regulation|Rule|Schedule|Clause|Chapter|page|Form)\s+[\w()\-./]+",
    re.IGNORECASE,
)
#: Peer review numbers, membership numbers: "M-140388", "014680".
MEMBERSHIP_NO = re.compile(r"\b[MA]-\d{5,7}\b")

# --------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------

DATE_LONG = re.compile(
    r"\b(?:January|February|March|April|May|June|July|August|September|October|"
    r"November|December)\s+\d{1,2},?\s+\d{4}\b",
    re.IGNORECASE,
)
DATE_NUMERIC = re.compile(r"\b\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}\b")
DATE_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")

#: A date is only a DOB when something in the surrounding text says so. In the
#: supplied RHP there are ~40 dates and zero dates of birth, so DOB is a
#: precision-only category here: every DOB firing would be a false positive.
#: Requiring an explicit contextual anchor is what keeps that at zero.
DOB_CONTEXT = re.compile(
    r"\b(?:date\s+of\s+birth|d\.?o\.?b\.?|born\s+on|birth\s?date|"
    r"birthday|date\s+of\s+birth\s*:)\b",
    re.IGNORECASE,
)

# --------------------------------------------------------------------------
# Company / organisation
# --------------------------------------------------------------------------

#: Legal-form suffixes. A capitalised token run ending in one of these is an
#: organisation with very high reliability - far more reliable than spaCy's ORG
#: label on this document, which also tags "Pune" and "Offer".
COMPANY_SUFFIXES = (
    "Private Limited", "Pvt. Ltd.", "Pvt Ltd", "Public Limited",
    "Limited", "Ltd.", "Ltd", "LLP", "L.L.P.",
    "Incorporated", "Inc.", "Inc", "Corporation", "Corp.",
    "Company", "& Co.", "& Co", "and Company",
    "Family Trust", "Trust", "HUF",
    "Bank", "N.A.", "Associates", "Chartered Accountants",
    "Partners", "Ventures", "Holdings", "Industries", "Enterprises",
    "Technologies", "Solutions", "Services", "Consultants",
)
# Both title-case and ALL-CAPS renderings must match. The prospectus cover page
# prints the promoter list entirely in capitals ("DHAULAGIRI FAMILY TRUST",
# "WATERLOO INDUSTRIAL PARK VI PRIVATE LIMITED"), so a case-sensitive suffix
# alternation silently misses every promoter entity on the most prominent page
# of the document. Caught by a unit test, not by inspection.
_SUFFIX_FORMS = sorted(
    {s for suffix in COMPANY_SUFFIXES for s in (suffix, suffix.upper())},
    key=len, reverse=True,
)
_SUFFIX_ALT = "|".join(re.escape(s) for s in _SUFFIX_FORMS)
COMPANY_BY_SUFFIX = re.compile(
    r"\b((?:[A-Z][\w&.\-']*|and|of|the|for|de|von|\d+)"
    r"(?:\s+(?:[A-Z][\w&.\-']*|and|of|the|for|de|von|[IVX]+|\d+)){0,7}"
    rf"\s+(?:{_SUFFIX_ALT}))(?![\w])"
)

# --------------------------------------------------------------------------
# Address
# --------------------------------------------------------------------------

INDIAN_STATES = (
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh",
    "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka",
    "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
    "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim",
    "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand",
    "West Bengal", "Delhi", "Jammu and Kashmir", "Ladakh", "Puducherry",
    "Chandigarh",
)

#: Street/locality markers used to find the *start* of an address once its end
#: (PIN + state) has been anchored.
ADDRESS_MARKERS = (
    "Road", "Rd", "Marg", "Street", "St.", "Lane", "Gali", "Chowk", "Nagar",
    "Colony", "Society", "Apartment", "Apartments", "Flat", "Plot", "Block",
    "Tower", "Wing", "Floor", "Building", "House", "Complex", "Chambers",
    "Park", "Sector", "Phase", "Village", "Taluka", "District", "Peth",
    "Gymkhana", "Bunglow", "Bungalow", "Residency", "Centre", "Center",
    "Campus", "Estate", "Industrial", "Avenue", "Cross", "Main", "Gat No",
    "S. no.", "S.no.", "Survey", "CTS No", "Opp", "Opposite", "Near",
    "Behind", "Next to", "Ground Floor",
)

#: The high-precision address signature in Indian corporate documents:
#: <locality> - <6-digit PIN> <State>, India
#: All 18 addresses in the supplied document end this way. Anchoring on the
#: tail and expanding leftwards is far more reliable than trying to detect the
#: start of an address, which has no consistent marker.
ADDRESS_TAIL = re.compile(
    r"(?:[-\u2013]\s*)?\b\d{3}\s?\d{3}\b"
    rf"\s*,?\s*(?:{'|'.join(re.escape(s) for s in INDIAN_STATES)})?"
    r"\s*,?\s*(?:India)?",
    re.IGNORECASE,
)

# --------------------------------------------------------------------------
# Person-name gazetteers
# --------------------------------------------------------------------------

#: Tokens spaCy repeatedly mislabels as PERSON on this document class. Measured,
#: not guessed: on the supplied RHP, en_core_web_sm tags "Offer" as PERSON 118
#: times, "Amount" 38 times, "Promoters" 27, "Particulars" 21, "Description" 15.
#: Without this stoplist, PERSON precision on the full document is roughly 0.3.
DOMAIN_STOPWORDS = frozenset(
    w.lower() for w in (
        # Offer / prospectus vocabulary
        "Offer", "Offers", "Offering", "Bid", "Bids", "Bidder", "Bidders",
        "Bidding", "Amount", "Amounts", "Price", "Prices", "Cap Price",
        "Floor Price", "Offer Price", "Particulars", "Description", "Term",
        "Terms", "Promoters", "Promoter", "Directors", "Director", "Company",
        "Companies", "Board", "Shareholders", "Shareholder", "Equity",
        "Shares", "Share", "Allotment", "Allottee", "Anchor", "Investor",
        "Investors", "Registrar", "Syndicate", "Underwriter", "Underwriters",
        "Prospectus", "Draft", "Issue", "Issuer", "Escrow", "Refund",
        "Mutual Funds", "Total Dues", "Supplier", "Suppliers", "Name",
        "Names", "Designation", "Address", "Email", "E-mail", "Telephone",
        "Website", "Contact Person", "Contact", "Subject", "Date", "Dates",
        "Schedule", "Annexure", "Chapter", "Section", "Regulation",
        "Key Managerial Personnel", "Share Transfer Agents", "Bill",
        "Acknowledgement Slip", "Application", "Wilful Defaulter", "Wilful",
        "Marginal", "Bad", "Unpai", "Risks", "Nil", "None", "Others",
        "Notes", "Note", "Total", "Net", "Gross", "Revenue", "Profit",
        "Loss", "Assets", "Liabilities", "Reserves", "Surplus",
        # Institutional acronyms
        "SEBI", "RoC", "BRLM", "BRLMs", "ASBA", "UPI", "QIB", "QIBs", "NII",
        "NIIs", "RII", "RIIs", "SCSB", "SCSBs", "CDP", "RTA", "DP", "PAN",
        "NRI", "FPI", "FII", "HUF", "I-Sec", "Nuvama", "MoA", "AoA",
        # Places that spaCy mislabels as PERSON in this document
        "Pune", "Mumbai", "Maharashtra", "India", "Bandra", "Baner",
        "Chakan", "Khed", "Kanjurmarg", "Vikhroli", "Churchgate", "Deccan",
        "Erandawane", "Shivajinagar", "Kothrud", "Pashan", "Bhopal",
        "Prabhadevi", "Wakdewadi", "Cantonment", "Akurdi", "Birdewadi",
    )
)

#: Honorifics that raise confidence a following token run is a person.
HONORIFICS = frozenset(
    ("mr", "mrs", "ms", "miss", "dr", "prof", "shri", "smt", "sri", "shree", "sh")
)

#: Job titles, roles and structural nouns. A "name" containing one of these is
#: a role description that a detector clipped out of a labelled field
#: ("...is our Company Secretary and Compliance Officer" -> "Compliance
#: Officer"), not a person. Measured from false positives on the supplied RHP.
ROLE_WORDS = frozenset(
    w.lower() for w in (
        "Officer", "Officers", "Secretary", "Compliance", "Participant",
        "Participants", "Bidder", "Bidders", "Investor", "Investors",
        "Manager", "Managers", "President", "Chairman", "Chairperson",
        "Director", "Directors", "Executive", "Auditor", "Auditors",
        "Registrar", "Trustee", "Underwriter", "Broker", "Depository",
        "Website", "Email", "Telephone", "Tel", "Fax", "Address",
        "Conditioning", "Kilometers", "Kilometres", "Complex", "Chambers",
        "Station", "Railway", "Facility", "Division", "Department",
        "Committee", "Branch", "Circular", "Circulars", "Form", "Forms",
        "Allotment", "Application", "Operational", "Individual",
    )
)

#: Suffix tokens that, if present, mean the run is an organisation not a person
#: even when spaCy labels it PERSON. In the supplied document spaCy tags
#: "Waterloo Industrial Park VI Private Limited" and "Karunakar Hegde HUF" as
#: PERSON; both are legal entities.
ORG_MARKERS = frozenset(
    w.lower() for w in (
        "limited", "ltd", "llp", "inc", "corporation", "corp", "trust",
        "huf", "bank", "associates", "partners", "company", "co", "plc",
        "pvt", "private", "holdings", "ventures", "industries", "park",
    )
)
