"""Core data contracts.

Every stage of the pipeline speaks in these types. They are Pydantic models
rather than dicts for three concrete reasons:

1.  The manifest and the evaluation exchange format are *serialised contracts*
    consumed by a separate process (the evaluator). Schema drift between the
    producer and the consumer is the single most likely silent failure in an
    eval-first system, so the schema is validated at both ends.
2.  Offsets are the coordinate system shared by detection, ground truth and
    the DOCX writer. An off-by-one here corrupts the output document *and*
    silently inflates the metrics. Validators catch impossible spans early.
3.  Self-documenting: a reviewer can read this one file and understand the
    whole information flow.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PIIType(str, Enum):
    """PII categories.

    The nine required by the assignment, plus NATIONAL_ID.

    NATIONAL_ID exists because the supplied document is an Indian Red Herring
    Prospectus: it contains no US Social Security Numbers, but it does contain
    Director Identification Numbers (DINs), which are the direct functional
    analogue - a government-issued identifier permanently bound to one natural
    person. Redacting names while leaving the DIN intact would be a re-
    identification hole, since DIN -> name is a public MCA lookup. Adding the
    category is also the concrete demonstration of the "how would you extend it
    to a new PII type" criterion in the assignment.
    """

    PERSON = "PERSON"
    EMAIL = "EMAIL"
    PHONE = "PHONE"
    COMPANY = "COMPANY"
    ADDRESS = "ADDRESS"
    SSN = "SSN"
    CREDIT_CARD = "CREDIT_CARD"
    DOB = "DOB"
    IP_ADDRESS = "IP_ADDRESS"
    NATIONAL_ID = "NATIONAL_ID"


#: Categories that are structurally verifiable (checksum / grammar / library
#: validation) and therefore treated as high-trust during conflict resolution.
DETERMINISTIC_TYPES = frozenset(
    {
        PIIType.EMAIL,
        PIIType.PHONE,
        PIIType.SSN,
        PIIType.CREDIT_CARD,
        PIIType.IP_ADDRESS,
        PIIType.NATIONAL_ID,
    }
)


class Decision(str, Enum):
    """Terminal state of a candidate after resolution."""

    ACCEPTED = "ACCEPTED"
    REJECTED_NEGATIVE_CONTROL = "REJECTED_NEGATIVE_CONTROL"
    REJECTED_ALLOWLIST = "REJECTED_ALLOWLIST"
    REJECTED_LOW_CONFIDENCE = "REJECTED_LOW_CONFIDENCE"
    REJECTED_OVERLAP = "REJECTED_OVERLAP"
    REJECTED_ADJUDICATOR = "REJECTED_ADJUDICATOR"
    REJECTED_TYPE_DISABLED = "REJECTED_TYPE_DISABLED"
    #: The value is something this tool previously generated. Re-redacting it
    #: would mangle a pseudonym and break idempotency.
    REJECTED_ALREADY_PSEUDONYM = "REJECTED_ALREADY_PSEUDONYM"


class Segment(BaseModel):
    """One addressable unit of the source document.

    A segment is a paragraph, a table cell, a header or a footer. It is the
    *chunking unit* for NER: chunking by character count would slice entity
    boundaries in half, whereas a paragraph boundary is guaranteed never to
    split an address or a person name in this document class.

    ``runs`` records the character length of each formatting run inside the
    segment. This is what allows the writer to map a span expressed in segment
    coordinates back onto the DOCX runs it straddles, so that a name split as
    ``["Kushal ", "Subbayya", " Hegde"]`` across three runs is still replaced
    as one unit without discarding the bold/italic properties of each run.
    """

    model_config = ConfigDict(frozen=False)

    id: str = Field(description="Stable, deterministic segment identifier.")
    text: str = Field(description="Canonical (whitespace-normalised) text.")
    kind: str = Field(default="paragraph", description="paragraph|table_cell|header|footer")
    run_lengths: list[int] = Field(default_factory=list)
    location: dict[str, Any] = Field(
        default_factory=dict,
        description="Adapter-specific address, e.g. {'body_index': 12, 'row': 3, 'col': 1}.",
    )

    @property
    def fingerprint(self) -> str:
        """Content hash, used for the boilerplate cache.

        RHPs repeat whole blocks verbatim - the HDFC Bank contact block appears
        three times in the supplied document. Hashing lets us reuse detection
        results instead of re-running NER on identical text.
        """
        return hashlib.blake2b(self.text.encode("utf-8"), digest_size=16).hexdigest()


class Document(BaseModel):
    """Adapter-independent document representation."""

    source_path: str
    source_format: str
    segments: list[Segment]

    @property
    def total_chars(self) -> int:
        return sum(len(s.text) for s in self.segments)


class Candidate(BaseModel):
    """A proposed PII span, before conflict resolution.

    Multiple detectors independently propose candidates over the same text.
    Nothing is mutated until resolution has run, which is what makes the
    conflict-resolution layer possible at all: a sequential
    find-and-replace-per-detector design destroys the information needed to
    reconcile disagreements.
    """

    model_config = ConfigDict(frozen=False)

    segment_id: str
    start: int
    end: int
    text: str
    type: PIIType
    detector: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: str = Field(
        default="",
        description="Human-readable reason this span was proposed. Surfaces in the audit trail.",
    )
    decision: Decision | None = None
    decision_reason: str = ""

    @model_validator(mode="after")
    def _check_offsets(self) -> "Candidate":
        if self.end <= self.start:
            raise ValueError(f"empty or inverted span [{self.start}:{self.end}]")
        if len(self.text) != self.end - self.start:
            raise ValueError(
                f"span text length {len(self.text)} does not match offsets "
                f"[{self.start}:{self.end}] in segment {self.segment_id}"
            )
        return self

    @property
    def length(self) -> int:
        return self.end - self.start

    def overlaps(self, other: "Candidate") -> bool:
        return (
            self.segment_id == other.segment_id
            and self.start < other.end
            and other.start < self.end
        )


class Entity(BaseModel):
    """A unique real-world referent, linked across all its surface forms.

    This is the difference between redaction and pseudonymisation. Replacing
    every occurrence independently yields a document where the same person is
    three different fake people; the document loses its analytical value and a
    reader can no longer follow "who did what". Linking occurrences to one
    Entity and assigning one pseudonym preserves the referential structure.
    """

    entity_id: str
    type: PIIType
    canonical: str = Field(description="Canonical surface form (longest/most complete).")
    surface_forms: list[str] = Field(default_factory=list)
    replacement: str = ""
    occurrences: int = 0
    confidence: float = 1.0

    def redacted_dump(self, salt: str) -> dict[str, Any]:
        """Serialise WITHOUT the original PII.

        The manifest is an audit artifact that will sit in a repository and be
        attached to a submission form. Writing the original -> fake mapping
        into it would recreate exactly the disclosure the tool exists to
        prevent. Instead we emit a salted hash: an auditor holding the source
        document can verify a specific value was handled, but the manifest
        alone leaks nothing.
        """
        digest = hashlib.blake2b(
            (salt + self.canonical).encode("utf-8"), digest_size=12
        ).hexdigest()
        return {
            "entity_id": self.entity_id,
            "type": self.type.value,
            "source_hash": f"blake2b:{digest}",
            "surface_form_count": len(self.surface_forms),
            "replacement": self.replacement,
            "occurrences": self.occurrences,
            "confidence": round(self.confidence, 4),
        }


class CheckResult(BaseModel):
    """Outcome of one deterministic verification check."""

    name: str
    passed: bool
    severity: str = Field(default="error", description="error|warning|info")
    detail: str = ""
    metrics: dict[str, float] = Field(default_factory=dict)
    #: Machine-readable repair instructions consumed by the correction loop.
    repair_hints: list[dict[str, Any]] = Field(default_factory=list)


class IterationRecord(BaseModel):
    """One trip around the detect -> apply -> verify loop.

    Recorded so the final artifact answers, without re-running anything:
    what was produced, what was checked, what failed, what was corrected, and
    why the accepted output was accepted.
    """

    iteration: int
    candidates_proposed: int
    candidates_accepted: int
    entities: int
    replacements_applied: int
    checks: list[CheckResult]
    repairs_applied: list[str] = Field(default_factory=list)
    passed: bool = False
    duration_seconds: float = 0.0


class RunManifest(BaseModel):
    """The complete, privacy-safe audit record of one redaction run."""

    schema_version: str = "1.1.0"
    run_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source_file: str
    source_sha256: str
    output_file: str
    config_fingerprint: str
    pseudonym_seed_fingerprint: str
    document_stats: dict[str, int] = Field(default_factory=dict)
    entities: list[dict[str, Any]] = Field(default_factory=list)
    type_counts: dict[str, int] = Field(default_factory=dict)
    iterations: list[IterationRecord] = Field(default_factory=list)
    accepted: bool = False
    acceptance_reason: str = ""
    rejected_samples: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Sample of rejected candidates with reasons - the precision story.",
    )
    warnings: list[str] = Field(default_factory=list)
