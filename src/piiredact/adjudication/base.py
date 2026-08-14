"""Optional adjudication of low-confidence candidates.

Deliberate architectural position
---------------------------------
The core pipeline is fully deterministic and runs offline. That is a
*requirement*, not a limitation, for a tool whose input is by definition
sensitive: sending a prospectus containing directors' residential addresses to
a third-party API to ask "is this a name?" would be a privacy incident caused
by the privacy tool. Determinism is also what makes the evaluation numbers
reproducible - an LLM in the hot path means the same document can score
differently on two runs, and no regression gate can be trusted.

So an LLM is available here in exactly one, tightly-bounded role: a **second
opinion on spans the deterministic stack already flagged as uncertain**
(confidence below ``thresholds.adjudicate_below``). It can only *reject* a
candidate, never introduce one. Consequences:

* the recall floor is set entirely by deterministic code and cannot be lowered
  by a model failure, a timeout, or an outage;
* the blast radius of a bad model response is bounded to precision on spans
  that were already borderline;
* it is off by default (``adjudicator.provider: "null"``), so the reference
  numbers in the evaluation report are produced with zero network calls.

This is the generator/judge separation applied at the right layer: the
generator is deterministic, the judge is optional, and neither is trusted to
grade its own work - that is the evaluation harness's job, which is a third
component that imports neither.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from ..config import Settings
from ..logging_setup import get_logger
from ..models import Candidate

log = get_logger("adjudication")


class Adjudicator(ABC):
    enabled: bool = False

    @abstractmethod
    def review(
        self, candidates: list[Candidate], segment_text: dict[str, str]
    ) -> dict[str, bool]:
        """Return ``{"segment:start:end": is_really_pii}``.

        Omitted keys mean "no opinion" and the candidate is kept.
        """


class NullAdjudicator(Adjudicator):
    """Default. Keeps the pipeline deterministic and offline."""

    enabled = False

    def review(self, candidates, segment_text):
        return {}


def build_adjudicator(settings: Settings, repo_root: Path) -> Adjudicator:
    provider = settings.adjudicator.provider.lower()
    if provider in ("null", "none", "off", ""):
        return NullAdjudicator()
    if provider in ("llm", "anthropic", "openai"):
        from .llm_adjudicator import LLMAdjudicator

        try:
            return LLMAdjudicator(settings, repo_root)
        except Exception as exc:
            # Graceful degradation: a missing key or unreachable API must not
            # fail a redaction run. We fall back to deterministic-only and say
            # so loudly rather than silently changing behaviour.
            log.warning("adjudicator_unavailable", extra={
                "provider": provider, "error": str(exc),
                "impact": "falling back to deterministic-only adjudication",
            })
            return NullAdjudicator()
    log.warning("adjudicator_unknown_provider", extra={"provider": provider})
    return NullAdjudicator()
