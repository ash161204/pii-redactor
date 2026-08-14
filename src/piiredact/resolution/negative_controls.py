"""Negative controls: the explicit "this is NOT PII" layer.

The assignment's precision criterion asks, in effect: did you avoid redacting
things that merely look sensitive? A Red Herring Prospectus is close to a
worst case for this. It is packed with identifiers that share surface structure
with PII but identify a *company*, a *filing* or a *security* - all matters of
public record:

    CIN            U28129PN1979PLC141032    company registry number
    SEBI reg no.   INM000013004, INR000004058, INZ000166136, INBI00000063
    Firm reg no.   105215W/W100057          ICAI audit firm registration
    Peer review    014680
    Membership     M-140388
    Share counts   56,818,200 / 26,704,570
    Money          Rs 4,200.00 million
    URLs           sebi.gov.in/..., www.bseindia.com
    Dates          December 10, 2025 (x ~40; none are dates of birth)
    Page refs      "see ... on page 398"

Left ungated, a permissive SSN or credit-card pattern will chew digits out of
the middle of a CIN, and a naive "any capitalised phrase" heuristic will redact
"Securities and Exchange Board of India".

Design decision: this is a **veto layer, not a filter inside each detector**.
Two reasons.

1.  Single source of truth. Every detector proposing over the same text is
    gated by the same policy, so a new detector automatically inherits it.
2.  Auditability. A veto is *recorded* against the candidate with the rule that
    fired, so the audit trail can show a reviewer exactly which red herrings
    the system considered and deliberately declined. "Precision" becomes an
    inspectable list of decisions rather than a claim.

The stated policy, which the README repeats verbatim: *identifiers that
identify a corporate entity, a security, a filing or a document reference are
not treated as PII unless the value independently satisfies one of the required
PII categories.*
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from ..config import Settings
from ..logging_setup import get_logger
from ..models import Candidate, Decision, PIIType
from ..pseudonymize import is_pseudonym
from ..detection import patterns as P

log = get_logger("resolution.negative")

#: Built-in rules. Each is (rule name, compiled pattern, types it vetoes).
#: ``None`` for types means "veto for every type".
BUILTIN_RULES: tuple[tuple[str, re.Pattern[str], frozenset[PIIType] | None], ...] = (
    ("corporate_identity_number", P.CIN, None),
    ("sebi_registration_number", P.SEBI_REG, None),
    ("isin", P.ISIN, None),
    ("audit_firm_registration", P.FIRM_REG,
     frozenset({PIIType.SSN, PIIType.CREDIT_CARD, PIIType.PHONE, PIIType.NATIONAL_ID})),
    ("membership_number", P.MEMBERSHIP_NO, None),
    ("monetary_amount", P.MONEY, None),
    ("grouped_number", P.GROUPED_NUMBER,
     frozenset({PIIType.SSN, PIIType.CREDIT_CARD, PIIType.PHONE, PIIType.NATIONAL_ID})),
    ("percentage", P.PERCENT, None),
    ("url", P.URL, None),
    ("statutory_reference", P.STATUTE_REF, None),
)


class NegativeControlGate:
    """Applies veto rules to candidates.

    Also loads an operator-editable allowlist. The allowlist is the standard
    DLP escape hatch: when a specific value in a specific corpus keeps
    producing a false positive, an operator can suppress it without a code
    change and without weakening the detector for everyone else.
    """

    def __init__(self, settings: Settings, repo_root: Path) -> None:
        self.settings = settings
        self.rules = list(BUILTIN_RULES)
        self.allowlist: set[str] = set()
        self.allow_patterns: list[re.Pattern[str]] = []
        #: Populated from the document's own definitions section at run time.
        #: See resolution/glossary.py for why this is derived rather than hard-coded.
        self.defined_terms: set[str] = set()
        self._load_policy(repo_root / settings.negative_controls_file)
        self._load_allowlist(repo_root / settings.allowlist_file)

    def _load_policy(self, path: Path) -> None:
        if not path.exists():
            log.warning("negative_control_policy_missing", extra={"path": str(path)})
            return
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for rule in data.get("rules", []):
            try:
                compiled = re.compile(rule["pattern"], re.IGNORECASE if rule.get("ignore_case") else 0)
            except re.error as exc:
                log.error("negative_control_bad_regex", extra={
                    "rule": rule.get("name"), "error": str(exc)})
                continue
            types = rule.get("types")
            type_set = frozenset(PIIType(t) for t in types) if types else None
            self.rules.append((rule["name"], compiled, type_set))
        log.info("negative_controls_loaded", extra={"rules": len(self.rules)})

    def _load_allowlist(self, path: Path) -> None:
        if not path.exists():
            return
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("re:"):
                try:
                    self.allow_patterns.append(re.compile(line[3:].strip(), re.IGNORECASE))
                except re.error as exc:
                    log.error("allowlist_bad_regex", extra={"error": str(exc)})
            else:
                self.allowlist.add(line.lower())
        log.info("allowlist_loaded", extra={
            "literals": len(self.allowlist), "patterns": len(self.allow_patterns)})

    # ------------------------------------------------------------------
    def apply(self, candidates: list[Candidate], segment_text: dict[str, str]) -> list[Candidate]:
        """Mark vetoed candidates. Returns the full list with decisions set.

        Nothing is dropped here - rejected candidates are retained so the audit
        trail can report them. Dropping happens in the merger.
        """
        # Pre-compute protected regions per segment so each rule is run once
        # per segment rather than once per candidate.
        cache: dict[str, list[tuple[str, int, int, frozenset[PIIType] | None]]] = {}

        for candidate in candidates:
            if candidate.decision is not None:
                continue
            text = segment_text.get(candidate.segment_id, "")
            regions = cache.get(candidate.segment_id)
            if regions is None:
                regions = []
                for name, pattern, types in self.rules:
                    for match in pattern.finditer(text):
                        regions.append((name, match.start(), match.end(), types))
                cache[candidate.segment_id] = regions

            # Idempotency guard. Running the tool on its own output must be a
            # no-op: without this, a second pass replaces the fake email with a
            # different fake email, and any workflow that re-processes a file
            # silently produces a different document every time.
            if is_pseudonym(candidate.text):
                candidate.decision = Decision.REJECTED_ALREADY_PSEUDONYM
                candidate.decision_reason = (
                    "value was generated by this tool; re-redaction skipped"
                )
                continue

            if self._is_defined_term(candidate):
                candidate.decision = Decision.REJECTED_NEGATIVE_CONTROL
                candidate.decision_reason = (
                    "matches a term defined in the document's own glossary"
                )
                continue

            if self._allowlisted(candidate.text):
                candidate.decision = Decision.REJECTED_ALLOWLIST
                candidate.decision_reason = "matched operator allowlist"
                continue

            for name, start, end, types in regions:
                if types is not None and candidate.type not in types:
                    continue
                # Veto only if the candidate is *contained in* or coincident
                # with the protected region. A long address that merely happens
                # to contain a URL is not vetoed wholesale.
                if start <= candidate.start and candidate.end <= end:
                    candidate.decision = Decision.REJECTED_NEGATIVE_CONTROL
                    candidate.decision_reason = f"inside negative control '{name}'"
                    break

        rejected = sum(
            1 for c in candidates
            if c.decision in (Decision.REJECTED_NEGATIVE_CONTROL, Decision.REJECTED_ALLOWLIST)
        )
        log.info("negative_controls_applied", extra={
            "candidates": len(candidates), "vetoed": rejected})
        return candidates

    def load_glossary(self, document) -> int:
        """Harvest defined terms from the document and enable the glossary veto."""
        from .glossary import GlossaryHarvester

        self.defined_terms = GlossaryHarvester().harvest(document)
        return len(self.defined_terms)

    def _is_defined_term(self, candidate: Candidate) -> bool:
        # Only PERSON and COMPANY are confusable with document vocabulary.
        # A defined term can never suppress an email, phone or checksum-validated
        # identifier, so the privacy floor is unaffected by this veto.
        if candidate.type not in (PIIType.PERSON, PIIType.COMPANY):
            return False
        from .glossary import matches_defined_term

        return matches_defined_term(candidate.text, self.defined_terms)

    def _allowlisted(self, value: str) -> bool:
        normalised = value.strip().lower()
        if normalised in self.allowlist:
            return True
        return any(p.fullmatch(value.strip()) for p in self.allow_patterns)

    def is_negative_control(self, value: str) -> str | None:
        """Public helper used by the evaluation harness for negative-control FPR."""
        for name, pattern, _ in self.rules:
            if pattern.fullmatch(value.strip()):
                return name
        return None
