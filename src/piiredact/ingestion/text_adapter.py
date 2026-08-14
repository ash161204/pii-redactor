"""Plain-text adapter.

Exists mainly so unit tests and golden cases can exercise the full detection
and resolution stack without constructing DOCX fixtures - fast tests get run,
slow tests get skipped.
"""

from __future__ import annotations

from pathlib import Path

from ..models import Document
from .base import DocumentAdapter


class TextAdapter(DocumentAdapter):
    format_name = "text"
    extensions = (".txt",)

    def read(self, path: Path) -> Document:
        raw = path.read_text(encoding="utf-8", errors="replace")
        segments = []
        for i, line in enumerate(raw.split("\n")):
            seg = self.make_segment(f"p{i}", line, location={"line": i})
            if seg:
                segments.append(seg)
        return Document(source_path=str(path), source_format="text", segments=segments)

    def write(self, path: Path, out_path: Path, edits) -> None:
        raw = path.read_text(encoding="utf-8", errors="replace")
        lines = raw.split("\n")
        from .base import canonicalize

        out_lines = []
        for i, line in enumerate(lines):
            spans = edits.get(f"p{i}")
            text = canonicalize(line)
            if spans:
                for start, end, repl in sorted(spans, key=lambda s: s[0], reverse=True):
                    text = text[:start] + repl + text[end:]
            out_lines.append(text if (spans or canonicalize(line)) else line)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text("\n".join(out_lines), encoding="utf-8")
