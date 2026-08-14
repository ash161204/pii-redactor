"""Email and IP address detectors.

Both categories are structurally verifiable, so both are high priority: when
they overlap with a statistical detector's guess, the deterministic result
should win.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable

from ..models import Candidate, PIIType, Segment
from . import patterns as P
from .base import Detector


class EmailDetector(Detector):
    """Email addresses.

    Two precision guards matter here:

    * A URL like ``www.sebi.gov.in/...?doRecognisedFpi=yes&intmId=34`` contains
      no ``@``, so it cannot match - but a *mailto:* prefix and adjacent
      punctuation can distort the boundaries, so trailing punctuation is
      trimmed explicitly rather than left to the regex.
    * The document lists several emails comma-separated inside one cell
      (``siddharth.jadhav@hdfcbank.com, sachin.gawade@hdfcbank.com``); each must
      be a separate candidate so each gets its own pseudonym, otherwise the
      whole run collapses into one fake address and the document's
      "five different bankers" structure is lost.
    """

    name = "email_regex"
    produces = (PIIType.EMAIL,)
    priority = 100

    def detect(self, segment: Segment) -> Iterable[Candidate]:
        if "@" not in segment.text:
            return
        for match in P.EMAIL.finditer(segment.text):
            start, end = match.span()
            value = match.group(0)
            # Trim trailing punctuation the TLD pattern may have absorbed.
            while value and value[-1] in ".,;:)]}>\"'":
                value = value[:-1]
                end -= 1
            if not value or "@" not in value:
                continue
            local, _, domain = value.partition("@")
            if not local or "." not in domain:
                continue
            yield self._candidate(
                segment, start, end, PIIType.EMAIL, 0.99,
                evidence=f"RFC-shaped address, domain '{domain.split('.')[-1]}' TLD",
            )


class IPAddressDetector(Detector):
    """IPv4 / IPv6 addresses, validated with the stdlib ``ipaddress`` module.

    The supplied RHP contains **zero** IP addresses, which makes this a pure
    precision test. The failure mode to avoid is a dotted-quad regex firing on
    version strings ("2.13.4"), section numbers ("11/3, 11/4"), or decimal
    figures. Requiring ``ipaddress`` to parse the value, plus rejecting
    anything with leading zeros or an adjacent digit, holds this at 0 false
    positives on the document.
    """

    name = "ip_validated"
    produces = (PIIType.IP_ADDRESS,)
    priority = 95

    _VERSION_CONTEXT = re.compile(
        r"\b(?:version|v|rev|clause|section|para|no\.?)\s*$", re.IGNORECASE
    )

    def detect(self, segment: Segment) -> Iterable[Candidate]:
        text = segment.text
        if "." in text:
            for match in P.IPV4.finditer(text):
                value = match.group(1)
                octets = value.split(".")
                # "01.2.3.4" is not a valid presentation-format address, and
                # leading zeros are a strong signal of a numbered reference.
                if any(len(o) > 1 and o[0] == "0" for o in octets):
                    continue
                try:
                    ip = ipaddress.ip_address(value)
                except ValueError:
                    continue
                if self._VERSION_CONTEXT.search(text[max(0, match.start() - 12): match.start()]):
                    continue
                confidence = 0.98 if ip.is_global else 0.90
                yield self._candidate(
                    segment, *match.span(1), PIIType.IP_ADDRESS, confidence,
                    evidence=f"valid IPv4 ({'global' if ip.is_global else 'private/reserved'})",
                )
        if ":" in text:
            for match in P.IPV6.finditer(text):
                try:
                    ipaddress.ip_address(match.group(0))
                except ValueError:
                    continue
                yield self._candidate(
                    segment, *match.span(), PIIType.IP_ADDRESS, 0.97,
                    evidence="valid IPv6",
                )
