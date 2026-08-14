"""Detector contract and registry.

Detectors are independent strategies. Each one sees the whole segment and
proposes candidates; none of them mutates text. That separation is what makes
the conflict-resolution layer possible and what makes "add a new PII type"
a matter of writing one class and flipping one config flag, rather than
threading a new branch through a monolithic replace loop.

Two kinds of detector exist:

``Detector``
    Stateless, segment-local. Runs in pass 1.

``SecondPassDetector``
    Sees the *resolved entity registry* from pass 1 and may propose further
    candidates. This is what enables cross-signal reinforcement: once
    "Sarthak Malvadkar" is a confirmed PERSON and
    ``Sarthak.malvadkar@kshinterantional.com`` is a confirmed EMAIL, the
    system can infer that the bare surname "Malvadkar" elsewhere in the
    document refers to the same person and must also be redacted.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable

from ..config import Settings
from ..models import Candidate, PIIType, Segment


class Detector(ABC):
    """Base strategy for first-pass detection."""

    name: str = "abstract"
    produces: tuple[PIIType, ...] = ()
    #: Higher priority wins overlap conflicts at equal confidence. Structurally
    #: validated detectors (Luhn, phonenumbers, ipaddress) outrank statistical
    #: ones, because a checksum is stronger evidence than a model's guess.
    priority: int = 50
    #: If False, the fast-path filter may skip this detector on segments with
    #: no capitalisation. Only safe for detectors that need capital letters.
    needs_capitals: bool = False

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @abstractmethod
    def detect(self, segment: Segment) -> Iterable[Candidate]: ...

    def _candidate(
        self,
        segment: Segment,
        start: int,
        end: int,
        pii_type: PIIType,
        confidence: float,
        evidence: str = "",
    ) -> Candidate:
        return Candidate(
            segment_id=segment.id,
            start=start,
            end=end,
            text=segment.text[start:end],
            type=pii_type,
            detector=self.name,
            confidence=confidence,
            evidence=evidence,
        )


class SecondPassDetector(Detector):
    """Detector that runs after entity linking, with knowledge of the registry."""

    def detect(self, segment: Segment):  # pragma: no cover - not used in pass 1
        return []

    @abstractmethod
    def detect_with_context(
        self, segment: Segment, context: dict
    ) -> Iterable[Candidate]: ...


class DetectorRegistry:
    """Builds the active detector set from configuration.

    Everything is constructed here and nowhere else, so "which detectors ran"
    is a single, inspectable fact recorded in the manifest - essential for the
    ablation study, where the only thing that changes between runs is which
    strategies are enabled.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._first_pass: list[Detector] = []
        self._second_pass: list[SecondPassDetector] = []
        self._build()

    def _build(self) -> None:
        from .address import AddressDetector
        from .alias import AliasExpansionDetector
        from .company import CompanySuffixDetector, OrgNerDetector
        from .context_anchored import ContextAnchoredDetector
        from .financial import CreditCardDetector
        from .identity import DOBDetector, NationalIdDetector, SSNDetector
        from .network import EmailDetector, IPAddressDetector
        from .person import PersonNerDetector
        from .phone import PhoneDetector

        toggles = self.settings.detectors
        table: list[tuple[bool, type[Detector]]] = [
            (toggles.email, EmailDetector),
            (toggles.phone, PhoneDetector),
            (toggles.ssn, SSNDetector),
            (toggles.credit_card, CreditCardDetector),
            (toggles.ip_address, IPAddressDetector),
            (toggles.dob, DOBDetector),
            (toggles.national_id, NationalIdDetector),
            (toggles.company_suffix, CompanySuffixDetector),
            (toggles.address, AddressDetector),
            (toggles.context_anchored, ContextAnchoredDetector),
            (toggles.person_ner, PersonNerDetector),
            (toggles.org_ner, OrgNerDetector),
        ]
        for enabled, cls in table:
            if enabled:
                self._first_pass.append(cls(self.settings))

        if toggles.alias_expansion:
            self._second_pass.append(AliasExpansionDetector(self.settings))

        self._first_pass.sort(key=lambda d: -d.priority)

    @property
    def first_pass(self) -> list[Detector]:
        return self._first_pass

    @property
    def second_pass(self) -> list[SecondPassDetector]:
        return self._second_pass

    def describe(self) -> list[str]:
        return [d.name for d in self._first_pass] + [d.name for d in self._second_pass]
