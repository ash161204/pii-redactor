"""Ingestion contract and canonical text normalisation.

The single most important idea in this module is the **canonical coordinate
system**.

The supplied RHP contains text with irregular internal whitespace, produced by
the PDF-to-DOCX conversion: ``BID/OFFE R OPENS ON``, ``Sarthak  Malvadkar``,
non-breaking spaces, and soft hyphens. If ground-truth offsets are annotated on
one rendering of the text and predictions are produced on another, the matcher
silently misaligns and every metric it reports is a lie - usually an
optimistic one.

So: every adapter must emit text through :func:`canonicalize`, and the ground
truth is annotated against that same function. Offsets are then guaranteed
comparable. ``run_lengths`` preserves the mapping back to the physical DOCX
runs so the writer can still edit the original file in place.
"""

from __future__ import annotations

import re
import unicodedata
from abc import ABC, abstractmethod
from pathlib import Path

from ..models import Document, Segment

#: Characters the DOCX/PDF conversion pipeline emits that are visually a space
#: but are not U+0020. Left unnormalised they break every regex word boundary.
_SPACE_LIKE = dict.fromkeys(
    map(ord, "\u00a0\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008"
             "\u2009\u200a\u202f\u205f\u3000\u200b\ufeff\t"),
    " ",
)
#: Typographic variants normalised so one pattern matches all renderings.
_PUNCT_MAP = {
    ord("\u2018"): "'", ord("\u2019"): "'",
    ord("\u201c"): '"', ord("\u201d"): '"',
    ord("\u2013"): "-", ord("\u2014"): "-", ord("\u2212"): "-",
    ord("\u00ad"): "",  # soft hyphen: pure noise
}
_WS_RUN = re.compile(r" {2,}")


def canonicalize(text: str) -> str:
    """Map raw extracted text into the canonical coordinate system.

    Deliberately length-*changing* (collapsing runs of spaces), which is why it
    must be applied exactly once, at ingestion, before any offset is recorded.
    """
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(_SPACE_LIKE).translate(_PUNCT_MAP)
    text = _WS_RUN.sub(" ", text)
    return text.strip()


def canonical_key(text: str) -> str:
    """Aggressive key for cross-surface-form entity matching.

    ``Kushal  Subbayya  Hegde`` and ``KUSHAL SUBBAYYA HEGDE`` are the same
    person; this collapses both to the same key so the entity linker unifies
    them and they receive one pseudonym.
    """
    return re.sub(r"[^a-z0-9]+", " ", canonicalize(text).lower()).strip()


class DocumentAdapter(ABC):
    """Reads a source file into the canonical :class:`Document`."""

    format_name: str = "abstract"
    extensions: tuple[str, ...] = ()

    @abstractmethod
    def read(self, path: Path) -> Document: ...

    @abstractmethod
    def write(self, path: Path, out_path: Path, edits: dict[str, list[tuple[int, int, str]]]) -> None:
        """Apply ``{segment_id: [(start, end, replacement), ...]}`` to the source
        file and save to ``out_path``, preserving as much original structure as
        the format allows."""

    @staticmethod
    def make_segment(
        seg_id: str,
        raw: str,
        kind: str = "paragraph",
        run_lengths: list[int] | None = None,
        location: dict | None = None,
    ) -> Segment | None:
        text = canonicalize(raw)
        if not text:
            return None
        return Segment(
            id=seg_id,
            text=text,
            kind=kind,
            run_lengths=run_lengths or [len(text)],
            location=location or {},
        )


def get_adapter(path: Path) -> DocumentAdapter:
    """Dispatch on extension.

    An adapter registry (rather than an ``if path.endswith('.docx')`` in the
    pipeline) is what keeps the supplied document from being hard-coded: the
    same detection, resolution and verification stack runs unchanged over
    .docx, .md and .txt, and adding .pdf later is one new class.
    """
    from .docx_adapter import DocxAdapter
    from .markdown_adapter import MarkdownAdapter
    from .text_adapter import TextAdapter

    suffix = path.suffix.lower()
    for adapter_cls in (DocxAdapter, MarkdownAdapter, TextAdapter):
        if suffix in adapter_cls.extensions:
            return adapter_cls()
    raise ValueError(
        f"No adapter for '{suffix}'. Supported: .docx, .md, .markdown, .txt"
    )
