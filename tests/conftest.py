"""Shared fixtures.

The unit tests deliberately avoid the supplied document: they use small,
hand-written segments so that a failure points at one component. The document
is exercised separately by the `slow` integration tests and by the evaluation
suite, which is where end-to-end quality is measured.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from piiredact.config import Settings, load_settings  # noqa: E402
from piiredact.models import Segment  # noqa: E402


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def settings() -> Settings:
    return load_settings()


def make_segment(text: str, seg_id: str = "p0", kind: str = "paragraph") -> Segment:
    from piiredact.ingestion.base import canonicalize

    canonical = canonicalize(text)
    return Segment(id=seg_id, text=canonical, kind=kind,
                   run_lengths=[len(canonical)])


@pytest.fixture
def segment_factory():
    return make_segment


def detect_texts(detector, text: str, kind: str = "paragraph") -> list[str]:
    """Run one detector over one string, return the matched substrings."""
    segment = make_segment(text, kind=kind)
    return [c.text for c in detector.detect(segment)]


@pytest.fixture
def detect():
    return detect_texts


@pytest.fixture(scope="session")
def rhp_docx(repo_root: Path) -> Path:
    path = repo_root / "data" / "input" / "red_herring_prospectus.docx"
    if not path.exists():
        pytest.skip("supplied RHP fixture not present")
    return path


@pytest.fixture(scope="session")
def spacy_available() -> bool:
    try:
        import spacy

        spacy.load("en_core_web_sm")
        return True
    except Exception:
        return False
