"""Person name detection.

Measured baseline on the supplied document
------------------------------------------
Running ``en_core_web_sm`` over the RHP and counting its PERSON predictions
produces this top-of-list::

    118x  "Offer"        38x  "Amount"       27x  "Promoters"
     21x  "Particulars"  21x  "Kushal Subbayya Hegde"   15x  "Description"
     14x  "Directors"    11x  "Email"        10x  "Supplier"

Only one of those is a person. Out-of-the-box NER precision for PERSON on this
document is roughly 0.3, and it simultaneously *misses* real names that appear
in structured positions (``Contact Person: Lokesh Shah/ Soumavo Sarkar``)
because the surrounding text gives the model no sentence structure to work
with.

That single measurement is the justification for the whole architecture: a
model this unreliable cannot be the sole detector, and it also cannot simply be
thresholded away, because its recall on prose-embedded names is genuinely
useful. It has to be *gated* by deterministic rules and *complemented* by a
structural detector (see ``context_anchored.py``) and an alias expander (see
``alias.py``).

Gates applied here, in order:

1.  Legal-entity veto - a run containing "Limited", "Trust", "HUF" etc. is an
    organisation, whatever spaCy says. (spaCy labels
    "Waterloo Industrial Park VI Private Limited" and "Karunakar Hegde HUF"
    as PERSON.)
2.  Domain stoplist - measured from the counts above.
3.  Shape validation - a person name is title-cased or all-caps alphabetic
    tokens; it does not contain digits, '@', '|' or currency symbols.
4.  Token-count floor - a single bare token is only accepted when an honorific
    or a structural anchor supports it.
5.  Boundary repair - leading/trailing artefacts such as "| " (markdown table
    pipes) and trailing "/" (from "Eric Bacha/ Sachin Gawade") are trimmed, and
    slash-joined name lists are split into separate candidates.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..logging_setup import get_logger
from ..models import Candidate, PIIType, Segment
from . import patterns as P
from .base import Detector

log = get_logger("detect.person")

_HONORIFIC = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Dr|Prof|Shri|Smt|Sri|Shree|Sh)\.?\s+$", re.IGNORECASE
)
_NAME_TOKEN = re.compile(r"^(?:[A-Z][a-z'\-]+|[A-Z]{2,}|[A-Z]\.?)$")
_TRIM = " \t|*:;,.-/\u2013"


class _SpacyEngine:
    """Lazily-loaded, process-wide spaCy pipeline.

    Loaded once and shared: model load is ~1s and dominates runtime on small
    documents. Only the NER component is kept - the parser and lemmatiser are
    disabled, which roughly triples throughput and is a pure win because
    nothing downstream reads them.

    If the model is not installed the system degrades gracefully: NER-based
    detectors return nothing, a warning is logged and recorded in the manifest,
    and the deterministic detectors still run. A redaction tool that crashes
    because an optional model is missing is worse than one that redacts less
    and says so.
    """

    _instance: _SpacyEngine | None = None

    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self.nlp = None
        self.available = False
        try:
            import spacy

            self.nlp = spacy.load(model_name, disable=["parser", "lemmatizer", "tagger"])
            self.nlp.max_length = 5_000_000
            self.available = True
        except Exception as exc:
            log.warning("spacy_unavailable", extra={
                "model": model_name, "error": str(exc),
                "impact": "PERSON/ORG NER disabled; deterministic detectors unaffected",
            })

    @classmethod
    def get(cls, model_name: str) -> _SpacyEngine:
        if cls._instance is None or cls._instance.model_name != model_name:
            cls._instance = cls(model_name)
        return cls._instance

    def entities(self, text: str) -> list[tuple[str, int, int, str]]:
        if not self.available:
            return []
        doc = self.nlp(text[: self.nlp.max_length])
        return [(e.text, e.start_char, e.end_char, e.label_) for e in doc.ents]


def looks_like_person(name: str, min_tokens: int = 2) -> tuple[bool, str]:
    """Deterministic shape check. Shared with the second-pass alias detector."""
    name = name.strip(_TRIM)
    if not name:
        return False, "empty after trim"
    low = name.lower()
    if low in P.DOMAIN_STOPWORDS:
        return False, "domain stopword"
    tokens = name.split()
    if any(t.lower().rstrip(".,") in P.ORG_MARKERS for t in tokens):
        return False, "contains legal-entity marker"
    if any(t.lower().rstrip(".,") in P.ROLE_WORDS for t in tokens):
        return False, "contains a role/structural noun, not a name"
    if any(ch.isdigit() for ch in name) or any(ch in name for ch in "@|₹$%"):
        return False, "contains digit or non-name character"
    if len(tokens) < min_tokens:
        return False, f"only {len(tokens)} token(s)"
    if len(tokens) > 6:
        return False, "too many tokens for a person name"
    if not all(_NAME_TOKEN.match(t.strip(".,")) for t in tokens):
        return False, "token shape not name-like"
    # A run where *every* token is a stopword is document vocabulary, not a name.
    if all(t.lower() in P.DOMAIN_STOPWORDS for t in tokens):
        return False, "all tokens are domain vocabulary"
    return True, "shape ok"


class PersonNerDetector(Detector):
    name = "person_ner"
    produces = (PIIType.PERSON,)
    priority = 60
    needs_capitals = True

    def __init__(self, settings) -> None:
        super().__init__(settings)
        self.engine = _SpacyEngine.get(settings.spacy_model)
        self.min_tokens = settings.thresholds.person_min_tokens

    def detect(self, segment: Segment) -> Iterable[Candidate]:
        if not self.engine.available:
            return
        text = segment.text
        for _raw, start, end, label in self.engine.entities(text):
            if label != "PERSON":
                continue
            for sub_start, sub_end, sub_text in self._split_and_trim(text, start, end):
                ok, reason = self._accept(text, sub_start, sub_text)
                if not ok:
                    log.debug("person_rejected", extra={
                        "segment": segment.id, "reason": reason, "tokens": len(sub_text.split()),
                    })
                    continue
                confidence = self._score(text, sub_start, sub_text)
                yield self._candidate(
                    segment, sub_start, sub_end, PIIType.PERSON, confidence,
                    evidence=f"spaCy PERSON, gated ({reason})",
                )

    def _split_and_trim(self, text: str, start: int, end: int):
        """Trim artefacts and split slash/`and`-joined name lists.

        ``Contact Person: Eric Bacha/ Sachin Gawade/ Pravin Teli`` arrives from
        spaCy as one or two mangled spans. Each name must become its own
        candidate so each gets a distinct pseudonym.
        """
        raw = text[start:end]
        for part in re.split(r"\s*(?:/|\band\b|&)\s*", raw):
            if not part.strip(_TRIM):
                continue
            offset = raw.find(part)
            if offset < 0:
                continue
            p_start = start + offset
            lead = len(part) - len(part.lstrip(_TRIM))
            trail = len(part) - len(part.rstrip(_TRIM))
            s = p_start + lead
            e = p_start + len(part) - trail
            if e > s:
                yield s, e, text[s:e]

    def _accept(self, text: str, start: int, name: str) -> tuple[bool, str]:
        honorific = bool(_HONORIFIC.search(text[max(0, start - 10): start]))
        min_tokens = 1 if honorific else self.min_tokens
        return looks_like_person(name, min_tokens=min_tokens)

    def _score(self, text: str, start: int, name: str) -> float:
        confidence = 0.72  # base: spaCy PERSON that survived every gate
        left = text[max(0, start - 40): start]
        if _HONORIFIC.search(left):
            confidence += 0.15
        if re.search(r"(?:contact\s+person|name)\s*[:\-]\s*$", left, re.IGNORECASE):
            confidence += 0.15
        if len(name.split()) >= 3:
            confidence += 0.05
        return min(confidence, 0.95)
