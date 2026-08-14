"""Markdown adapter.

Included for a specific, practical reason: DOCX files are frequently handed
around as Markdown conversions (the copy of the RHP in this repository's
`data/input` was distributed that way). Supporting the format directly means
the evaluation harness can run over the exact text the ground truth was
annotated against, with no conversion step in between that could shift
offsets.

Markdown emphasis markers (`**bold**`) are *not* stripped: they are part of the
literal text, and stripping them would change offsets relative to the ground
truth. Instead the detectors are written to tolerate them, which is a useful
robustness property in its own right - real DOCX extractions contain similar
noise.
"""

from __future__ import annotations

from pathlib import Path

from ..models import Document
from .base import DocumentAdapter, canonicalize


class MarkdownAdapter(DocumentAdapter):
    format_name = "markdown"
    extensions = (".md", ".markdown")

    def read(self, path: Path) -> Document:
        raw = path.read_text(encoding="utf-8", errors="replace")
        segments = []
        for i, block in enumerate(raw.split("\n")):
            kind = "table_cell" if block.lstrip().startswith("|") else "paragraph"
            seg = self.make_segment(f"p{i}", block, kind=kind, location={"line": i})
            if seg:
                segments.append(seg)
        return Document(
            source_path=str(path), source_format="markdown", segments=segments
        )

    def write(self, path: Path, out_path: Path, edits) -> None:
        raw = path.read_text(encoding="utf-8", errors="replace")
        out_lines = []
        for i, line in enumerate(raw.split("\n")):
            spans = edits.get(f"p{i}")
            if not spans:
                out_lines.append(line)
                continue
            text = canonicalize(line)
            for start, end, repl in sorted(spans, key=lambda s: s[0], reverse=True):
                text = text[:start] + repl + text[end:]
            out_lines.append(text)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text("\n".join(out_lines), encoding="utf-8")
