#!/usr/bin/env python3
"""Reconstruct a real .docx from the Markdown rendering of the prospectus.

Why this script exists
----------------------
The assignment supplies a Red Herring Prospectus and asks for a redacted
**.docx** back. The copy distributed with this project arrived as a Markdown
conversion, so this script rebuilds a genuine Word document from it: real
paragraphs, real tables, real heading styles, and real *multi-run* paragraphs
produced from the ``**bold**`` spans.

That last property is the important one. Word fragments a paragraph into runs
at every formatting change, which is exactly what makes DOCX redaction hard - a
person's name is routinely split across three runs and a run-local detector
never sees it whole. Reconstructing the bold spans as separate runs means the
pipeline's cross-run span handling is exercised against a realistic document
rather than a synthetic single-run one.

The script is a *fixture builder*, not part of the pipeline. Anyone holding the
original .docx should skip it entirely and point the CLI at their file.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

#: Inline emphasis: **bold**, *italic*, ***bold italic***
_EMPHASIS = re.compile(r"(\*{1,3})(.+?)\1", re.DOTALL)
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_TABLE_SEPARATOR = re.compile(r"^\|[\s\-|:]+\|?\s*$")
_BULLET = re.compile(r"^[-*+]\s+(.*)$")


def parse_inline(text: str) -> list[tuple[str, bool, bool]]:
    """Split a line into (text, bold, italic) runs.

    Returns at least one run. Consecutive identical-format fragments are kept
    separate rather than merged, because the point of this fixture is to
    produce genuinely fragmented runs.
    """
    runs: list[tuple[str, bool, bool]] = []
    cursor = 0
    for match in _EMPHASIS.finditer(text):
        if match.start() > cursor:
            runs.append((text[cursor:match.start()], False, False))
        markers = len(match.group(1))
        bold = markers >= 2
        italic = markers in (1, 3)
        content = match.group(2)
        if content:
            runs.append((content, bold, italic))
        cursor = match.end()
    if cursor < len(text):
        runs.append((text[cursor:], False, False))
    return runs or [(text, False, False)]


def add_runs(paragraph, text: str) -> None:
    for content, bold, italic in parse_inline(text):
        if not content:
            continue
        run = paragraph.add_run(content)
        run.bold = bold
        run.italic = italic


def split_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def build(source: Path, destination: Path) -> None:
    lines = source.read_text(encoding="utf-8").split("\n")
    document = docx.Document()

    style = document.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(9)

    index = 0
    tables_built = 0
    paragraphs_built = 0

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if not stripped:
            index += 1
            continue

        # ---- table block ------------------------------------------------
        if stripped.startswith("|"):
            block: list[list[str]] = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                current = lines[index].strip()
                if not _TABLE_SEPARATOR.match(current):
                    block.append(split_row(current))
                index += 1
            if block:
                width = max(len(row) for row in block)
                table = document.add_table(rows=0, cols=width)
                table.style = "Table Grid"
                for row_cells in block:
                    row = table.add_row()
                    for col_index in range(width):
                        cell = row.cells[col_index]
                        value = row_cells[col_index] if col_index < len(row_cells) else ""
                        cell.paragraphs[0].text = ""
                        add_runs(cell.paragraphs[0], value)
                tables_built += 1
                document.add_paragraph()
            continue

        # ---- heading ----------------------------------------------------
        heading = _HEADING.match(stripped)
        if heading:
            level = min(len(heading.group(1)), 4)
            paragraph = document.add_heading(level=level)
            add_runs(paragraph, heading.group(2))
            if level <= 2:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraphs_built += 1
            index += 1
            continue

        # ---- bullet -----------------------------------------------------
        bullet = _BULLET.match(stripped)
        if bullet:
            paragraph = document.add_paragraph(style="List Bullet")
            add_runs(paragraph, bullet.group(1))
            paragraphs_built += 1
            index += 1
            continue

        # ---- body paragraph ---------------------------------------------
        paragraph = document.add_paragraph()
        add_runs(paragraph, stripped)
        paragraphs_built += 1
        index += 1

    # A header carrying the document title, so the ingestion layer's
    # header/footer traversal is exercised rather than assumed.
    section = document.sections[0]
    header_paragraph = section.header.paragraphs[0]
    header_paragraph.text = "KSH INTERNATIONAL LIMITED - RED HERRING PROSPECTUS"

    destination.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(destination))

    reloaded = docx.Document(str(destination))
    multi_run = sum(1 for p in reloaded.paragraphs if len(p.runs) > 1)
    print(f"wrote {destination}")
    print(f"  paragraphs      : {paragraphs_built}")
    print(f"  tables          : {tables_built}")
    print(f"  multi-run paras : {multi_run}  (these exercise cross-run span handling)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build(args.source, args.destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
