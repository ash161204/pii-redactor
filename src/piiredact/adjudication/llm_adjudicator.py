"""LLM adjudicator (optional, disabled by default).

Provider-agnostic by construction: the model is addressed through a small
adapter so switching between Anthropic, OpenAI or a self-hosted OpenAI-compatible
endpoint is a configuration change, not a code change. See DEPLOYMENT.md.

Safety properties enforced here, not left to the prompt:

* **Reject-only.** The response can only suppress a candidate. Anything else it
  says is discarded. A model cannot introduce a redaction, so it cannot damage
  recall.
* **Bounded exposure.** Only the candidate string and a short surrounding
  window are sent - never the whole document - and only for spans the
  deterministic stack already flagged as uncertain.
* **Bounded cost.** ``max_candidates`` caps the batch; one request covers the
  whole batch; a timeout applies.
* **Fail-open.** Any error, timeout, malformed response or missing key results
  in "no opinion", i.e. the deterministic decision stands. The privacy floor is
  never lowered by an infrastructure failure.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from ..config import Settings
from ..logging_setup import get_logger
from ..models import Candidate
from .base import Adjudicator

log = get_logger("adjudication.llm")

_WINDOW = 120


class LLMAdjudicator(Adjudicator):
    enabled = True

    def __init__(self, settings: Settings, repo_root: Path) -> None:
        self.settings = settings
        self.model = settings.adjudicator.model
        self.timeout = settings.adjudicator.timeout_seconds
        self.max_candidates = settings.adjudicator.max_candidates
        prompt_path = repo_root / settings.adjudicator.prompt_file
        self.prompt_template = (
            prompt_path.read_text(encoding="utf-8") if prompt_path.exists()
            else _FALLBACK_PROMPT
        )
        self._client, self._flavour = self._build_client()

    def _build_client(self):
        provider = self.settings.adjudicator.provider.lower()
        if provider in ("llm", "anthropic"):
            key = os.getenv("ANTHROPIC_API_KEY")
            if not key:
                raise RuntimeError("ANTHROPIC_API_KEY is not set")
            import anthropic

            return anthropic.Anthropic(api_key=key, timeout=self.timeout), "anthropic"
        if provider == "openai":
            key = os.getenv("OPENAI_API_KEY")
            if not key:
                raise RuntimeError("OPENAI_API_KEY is not set")
            from openai import OpenAI

            base_url = os.getenv("OPENAI_BASE_URL")  # supports self-hosted endpoints
            return OpenAI(api_key=key, base_url=base_url, timeout=self.timeout), "openai"
        raise RuntimeError(f"unsupported adjudicator provider: {provider}")

    # ------------------------------------------------------------------
    def review(
        self, candidates: list[Candidate], segment_text: dict[str, str]
    ) -> dict[str, bool]:
        batch = candidates[: self.max_candidates]
        if not batch:
            return {}

        items = []
        for index, candidate in enumerate(batch):
            text = segment_text.get(candidate.segment_id, "")
            left = text[max(0, candidate.start - _WINDOW): candidate.start]
            right = text[candidate.end: candidate.end + _WINDOW]
            items.append({
                "id": index,
                "value": candidate.text,
                "proposed_type": candidate.type.value,
                "detector_confidence": round(candidate.confidence, 2),
                "context": f"...{left}<<{candidate.text}>>{right}...",
            })

        prompt = self.prompt_template.replace(
            "{{CANDIDATES}}", json.dumps(items, ensure_ascii=False, indent=2)
        )

        try:
            raw = self._complete(prompt)
            verdicts = self._parse(raw, batch)
        except Exception as exc:
            log.warning("adjudication_failed", extra={
                "error": str(exc), "impact": "deterministic decisions stand"})
            return {}

        log.info("adjudication_complete", extra={
            "reviewed": len(batch),
            "rejected": sum(1 for v in verdicts.values() if v is False),
        })
        return verdicts

    def _complete(self, prompt: str) -> str:
        if self._flavour == "anthropic":
            response = self._client.messages.create(
                model=self.model,
                max_tokens=2000,
                messages=[{"role": "user", "content": prompt}],
            )
            return "".join(
                block.text for block in response.content if getattr(block, "type", "") == "text"
            )
        response = self._client.chat.completions.create(
            model=self.model,
            max_tokens=2000,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content or ""

    @staticmethod
    def _parse(raw: str, batch: list[Candidate]) -> dict[str, bool]:
        """Strictly parse the response; anything unparseable is 'no opinion'."""
        match = re.search(r"\[.*\]", raw, re.DOTALL)
        if not match:
            raise ValueError("no JSON array in adjudicator response")
        payload = json.loads(match.group(0))
        verdicts: dict[str, bool] = {}
        for item in payload:
            try:
                index = int(item["id"])
                is_pii = bool(item["is_pii"])
            except (KeyError, TypeError, ValueError):
                continue
            if not 0 <= index < len(batch):
                continue
            if is_pii:
                continue  # reject-only: an affirmative verdict changes nothing
            candidate = batch[index]
            verdicts[f"{candidate.segment_id}:{candidate.start}:{candidate.end}"] = False
        return verdicts


_FALLBACK_PROMPT = """You are auditing candidate PII spans from a financial \
prospectus. For each candidate, decide whether it is genuinely personally \
identifiable information about a natural person or a specific company, or \
whether it is a regulatory identifier, document reference, monetary figure or \
generic document vocabulary.

Return ONLY a JSON array: [{"id": 0, "is_pii": true, "reason": "..."}]

Candidates:
{{CANDIDATES}}
"""
