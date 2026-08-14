"""Typed configuration.

Policy (which detectors run, which thresholds, which categories are treated as
PII) lives in YAML; mechanism lives in Python. A compliance officer changing
"do not redact corporate addresses" should never touch a .py file, and the
config is validated on load so a typo fails loudly at startup instead of
silently disabling a detector.

Secrets never appear here - they come from the environment only.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from .models import PIIType

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "configs" / "default.yaml"


class DetectorToggles(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: bool = True
    phone: bool = True
    ssn: bool = True
    credit_card: bool = True
    ip_address: bool = True
    dob: bool = True
    national_id: bool = True
    person_ner: bool = True
    org_ner: bool = True
    company_suffix: bool = True
    address: bool = True
    context_anchored: bool = True
    alias_expansion: bool = True


class Thresholds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Global floor. Candidates below this are dropped before merging.
    confidence_min: float = 0.55
    #: Below this, a candidate is routed to the adjudicator (if one is enabled)
    #: rather than being accepted outright.
    adjudicate_below: float = 0.70
    #: A person name must have at least this many tokens unless it was found in
    #: a context-anchored position ("Contact Person: X").
    person_min_tokens: int = 2
    #: Whether alias expansion may propose *bare single tokens* ("Hegde",
    #: "Nuvama") derived from confirmed multi-token entities.
    #:
    #: Off by default. Measured on the supplied RHP, enabling it costs roughly
    #: 5 points of PERSON precision and 7 of COMPANY precision while adding
    #: almost nothing to entity-level recall, because every person it reaches
    #: is already redacted under a full-name form elsewhere. It is exposed as a
    #: flag rather than deleted because a stricter privacy posture may want it:
    #: a bare surname is weak PII, but it is not nothing.
    alias_bare_tokens: bool = False


class LoopConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Hard ceiling on correction attempts. Without this the loop can oscillate
    #: forever on an unfixable leak (e.g. PII rendered inside an image).
    max_iterations: int = 3
    #: Stop early if an iteration fixes nothing - repeating a no-op is waste.
    stop_on_no_progress: bool = True
    #: Accept an output that still has warnings but no errors.
    accept_with_warnings: bool = True


class PseudonymConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Deterministic seed => byte-identical output across runs and machines.
    #: Overridable via PII_PSEUDONYM_SEED for tenant isolation.
    seed: str = "pii-redactor-default-seed"
    #: Preserve the shape of the original (e.g. +91 XX XXXXXXXX stays a valid
    #: Indian-format number) so downstream format validators still pass.
    format_preserving: bool = True
    email_domain: str = "example.com"
    #: Emails/phones belonging to a known person are derived from that person's
    #: pseudonym, keeping the redacted document internally coherent.
    link_derived_identifiers: bool = True


class AdjudicatorConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: "null" (default, fully offline/deterministic) or "llm".
    provider: str = "null"
    model: str = "claude-sonnet-4-6"
    max_candidates: int = 40
    timeout_seconds: int = 30
    prompt_file: str = "prompts/adjudicator.md"


class AddressPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    redact_personal: bool = True
    redact_corporate: bool = True


class OutputConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manifest: bool = True
    audit_trail: bool = True
    spans_export: bool = True
    #: Never persist raw PII in artifacts. Turning this off is a deliberate,
    #: logged act (needed only when building ground truth locally).
    allow_raw_pii_in_artifacts: bool = False


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled_types: list[PIIType] = Field(default_factory=lambda: list(PIIType))
    detectors: DetectorToggles = Field(default_factory=DetectorToggles)
    thresholds: Thresholds = Field(default_factory=Thresholds)
    loop: LoopConfig = Field(default_factory=LoopConfig)
    pseudonyms: PseudonymConfig = Field(default_factory=PseudonymConfig)
    adjudicator: AdjudicatorConfig = Field(default_factory=AdjudicatorConfig)
    address_policy: AddressPolicy = Field(default_factory=AddressPolicy)
    output: OutputConfig = Field(default_factory=OutputConfig)
    spacy_model: str = "en_core_web_sm"
    #: Skip NER on segments with no capitalisation and no structural markers.
    #: On the supplied RHP this skips ~40% of segments at zero recall cost.
    fast_path_filter: bool = True
    negative_controls_file: str = "configs/policies/negative_controls.yaml"
    allowlist_file: str = "configs/policies/allowlist.txt"
    log_level: str = "INFO"
    log_format: str = "json"

    @property
    def fingerprint(self) -> str:
        """Hash of the effective config.

        Recorded in the manifest so a metric can always be traced back to the
        exact configuration that produced it. Without this, an evaluation
        number is not reproducible.
        """
        blob = json.dumps(self.model_dump(mode="json"), sort_keys=True)
        return hashlib.blake2b(blob.encode(), digest_size=8).hexdigest()

    def type_enabled(self, t: PIIType) -> bool:
        return t in self.enabled_types


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_settings(
    path: str | Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> Settings:
    """Load YAML config, apply environment overrides, then explicit overrides."""
    path = Path(path) if path else DEFAULT_CONFIG
    raw: dict[str, Any] = {}
    if path.exists():
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    env_over: dict[str, Any] = {}
    if seed := os.getenv("PII_PSEUDONYM_SEED"):
        env_over.setdefault("pseudonyms", {})["seed"] = seed
    if prov := os.getenv("PII_ADJUDICATOR_PROVIDER"):
        env_over.setdefault("adjudicator", {})["provider"] = prov
    if model := os.getenv("PII_ADJUDICATOR_MODEL"):
        env_over.setdefault("adjudicator", {})["model"] = model
    if lvl := os.getenv("PII_LOG_LEVEL"):
        env_over["log_level"] = lvl
    if spacy_model := os.getenv("PII_SPACY_MODEL"):
        env_over["spacy_model"] = spacy_model

    raw = _deep_merge(raw, env_over)
    if overrides:
        raw = _deep_merge(raw, overrides)
    return Settings.model_validate(raw)
