"""DOCX adapter: run-level reading and formatting-preserving writing.

Why this is the hard part
-------------------------
The naive implementation is::

    text = "\\n".join(p.text for p in doc.paragraphs)
    redacted = redact(text)
    new_doc.add_paragraph(redacted)

which returns a document that has lost every table, header, footer, style,
hyperlink and inline image. For a Red Herring Prospectus - a document whose
tables *are* the content - that is a destroyed deliverable.

Word stores a paragraph as a sequence of *runs*, each with its own formatting.
Word splits runs on spell-check state, revision marks and formatting changes,
so a single name is routinely fragmented::

    <w:r><w:t>Kushal </w:t></w:r>
    <w:r><w:rPr><w:b/></w:rPr><w:t>Subbayya</w:t></w:r>
    <w:r><w:t> Hegde</w:t></w:r>

A detector that only sees one run at a time will never find that name. So we
read the *concatenated* paragraph text (detection sees the whole name), record
each run's length, and on write project the span back onto the runs it
straddles: text is written into the first affected run, the remainder of the
straddled runs is emptied, and every run's ``rPr`` is left untouched. Bold
stays bold, the table cell stays a table cell, and the file still opens.
"""

from __future__ import annotations

from pathlib import Path

from ..logging_setup import get_logger
from ..models import Document, Segment
from .base import DocumentAdapter, canonicalize

log = get_logger("ingestion.docx")


class DocxAdapter(DocumentAdapter):
    format_name = "docx"
    extensions = (".docx",)

    # ---------------------------------------------------------------- read

    def read(self, path: Path) -> Document:
        import docx  # imported lazily so the CLI still starts without it

        document = docx.Document(str(path))
        segments: list[Segment] = []

        for idx, para in enumerate(document.paragraphs):
            seg = self._paragraph_segment(para, f"p{idx}", {"scope": "body", "index": idx})
            if seg:
                segments.append(seg)

        for t_idx, table in enumerate(document.tables):
            segments.extend(self._table_segments(table, f"t{t_idx}", {"scope": "body"}))

        # Headers and footers carry the running document title and, in real
        # prospectuses, sometimes the issuer contact block. Skipping them is a
        # classic silent recall hole.
        for s_idx, section in enumerate(document.sections):
            for part_name, part in (("hdr", section.header), ("ftr", section.footer)):
                if part is None:
                    continue
                for p_idx, para in enumerate(part.paragraphs):
                    seg = self._paragraph_segment(
                        para, f"{part_name}{s_idx}_p{p_idx}",
                        {"scope": part_name, "section": s_idx}, kind=part_name,
                    )
                    if seg:
                        segments.append(seg)
                for t_idx, table in enumerate(getattr(part, "tables", [])):
                    segments.extend(
                        self._table_segments(
                            table, f"{part_name}{s_idx}_t{t_idx}",
                            {"scope": part_name, "section": s_idx}, kind=part_name,
                        )
                    )

        log.info("document_ingested", extra={
            "path": str(path), "segments": len(segments),
            "chars": sum(len(s.text) for s in segments),
        })
        return Document(
            source_path=str(path), source_format="docx", segments=segments
        )

    def _paragraph_segment(self, para, seg_id, location, kind="paragraph") -> Segment | None:
        runs = para.runs
        if not runs:
            return None
        raw = "".join(r.text for r in runs)
        text = canonicalize(raw)
        if not text:
            return None
        return Segment(
            id=seg_id,
            text=text,
            kind=kind,
            run_lengths=[len(r.text) for r in runs],
            location={**location, "raw_len": len(raw)},
        )

    def _table_segments(self, table, prefix, location, kind="table_cell") -> list[Segment]:
        out: list[Segment] = []
        for r_idx, row in enumerate(table.rows):
            for c_idx, cell in enumerate(row.cells):
                for p_idx, para in enumerate(cell.paragraphs):
                    seg = self._paragraph_segment(
                        para,
                        f"{prefix}_r{r_idx}c{c_idx}p{p_idx}",
                        {**location, "table": prefix, "row": r_idx, "col": c_idx},
                        kind=kind,
                    )
                    if seg:
                        out.append(seg)
        return out

    # --------------------------------------------------------------- write

    def write(
        self,
        path: Path,
        out_path: Path,
        edits: dict[str, list[tuple[int, int, str]]],
    ) -> None:
        """Re-open the *original* file and apply edits in place.

        Re-opening rather than mutating the in-memory object used for reading
        matters for the correction loop: each repair iteration must start from
        the pristine document, otherwise iteration 2 would redact iteration 1's
        pseudonyms and the output would drift.
        """
        import docx

        document = docx.Document(str(path))
        applied = 0

        for idx, para in enumerate(document.paragraphs):
            applied += self._apply_to_paragraph(para, edits.get(f"p{idx}"))

        for t_idx, table in enumerate(document.tables):
            applied += self._apply_to_table(table, f"t{t_idx}", edits)

        for s_idx, section in enumerate(document.sections):
            for part_name, part in (("hdr", section.header), ("ftr", section.footer)):
                if part is None:
                    continue
                for p_idx, para in enumerate(part.paragraphs):
                    applied += self._apply_to_paragraph(
                        para, edits.get(f"{part_name}{s_idx}_p{p_idx}")
                    )
                for t_idx, table in enumerate(getattr(part, "tables", [])):
                    applied += self._apply_to_table(
                        table, f"{part_name}{s_idx}_t{t_idx}", edits
                    )

        out_path.parent.mkdir(parents=True, exist_ok=True)
        document.save(str(out_path))
        log.info("document_written", extra={
            "path": str(out_path), "edits_applied": applied,
        })

    def _apply_to_table(self, table, prefix, edits) -> int:
        applied = 0
        for r_idx, row in enumerate(table.rows):
            for c_idx, cell in enumerate(row.cells):
                for p_idx, para in enumerate(cell.paragraphs):
                    applied += self._apply_to_paragraph(
                        para, edits.get(f"{prefix}_r{r_idx}c{c_idx}p{p_idx}")
                    )
        return applied

    def _apply_to_paragraph(self, para, spans) -> int:
        """Project canonical-coordinate spans onto physical runs.

        Canonicalisation may have shortened the text (collapsed whitespace), so
        a canonical offset is not a raw offset. We rebuild the mapping by
        canonicalising incrementally: for each raw character we record what
        canonical index it landed on. This is O(n) per paragraph and exact,
        which matters because an off-by-one here writes a pseudonym into the
        middle of a word.
        """
        if not spans:
            return 0
        runs = para.runs
        if not runs:
            return 0

        raw = "".join(r.text for r in runs)
        raw_to_canon = _build_offset_map(raw)
        # Invert: canonical index -> first raw index producing it.
        canon_to_raw: dict[int, int] = {}
        for raw_i, canon_i in enumerate(raw_to_canon):
            if canon_i >= 0 and canon_i not in canon_to_raw:
                canon_to_raw[canon_i] = raw_i
        canon_len = max((c for c in raw_to_canon if c >= 0), default=-1) + 1

        # Run boundaries in raw coordinates.
        bounds: list[tuple[int, int]] = []
        cursor = 0
        for run in runs:
            bounds.append((cursor, cursor + len(run.text)))
            cursor += len(run.text)

        # Right-to-left so earlier offsets stay valid as we mutate.
        applied = 0
        for start, end, replacement in sorted(spans, key=lambda s: s[0], reverse=True):
            if start < 0 or end > canon_len or start >= end:
                log.warning("span_out_of_bounds", extra={
                    "start": start, "end": end, "canon_len": canon_len,
                })
                continue
            raw_start = canon_to_raw.get(start)
            raw_end = canon_to_raw.get(end, len(raw)) if end < canon_len else len(raw)
            if raw_start is None:
                continue
            if _replace_raw_range(runs, bounds, raw_start, raw_end, replacement):
                applied += 1
        return applied


def _build_offset_map(raw: str) -> list[int]:
    """For each raw character, the canonical index it maps to (-1 if dropped)."""
    import unicodedata

    from .base import _PUNCT_MAP, _SPACE_LIKE

    mapping: list[int] = []
    out_len = 0
    prev_space = True  # leading whitespace is stripped
    for ch in raw:
        norm = unicodedata.normalize("NFKC", ch)
        norm = norm.translate(_SPACE_LIKE).translate(_PUNCT_MAP)
        if norm == "":
            mapping.append(-1)
            continue
        if norm == " ":
            if prev_space:
                mapping.append(-1)
                continue
            prev_space = True
            mapping.append(out_len)
            out_len += 1
            continue
        prev_space = False
        mapping.append(out_len)
        out_len += len(norm)
    return mapping


def _replace_raw_range(runs, bounds, raw_start: int, raw_end: int, replacement: str) -> bool:
    """Write ``replacement`` over raw range, preserving each run's formatting."""
    touched = [
        i for i, (lo, hi) in enumerate(bounds)
        if lo < raw_end and raw_start < hi
    ]
    if not touched:
        return False

    first = touched[0]
    lo, hi = bounds[first]
    prefix = runs[first].text[: max(0, raw_start - lo)]
    if len(touched) == 1:
        suffix = runs[first].text[max(0, raw_end - lo):]
        runs[first].text = prefix + replacement + suffix
        return True

    # The span crosses runs: replacement text goes into the first run (keeping
    # its formatting), the middle runs are emptied, and the tail of the last
    # run is preserved.
    runs[first].text = prefix + replacement
    for i in touched[1:-1]:
        runs[i].text = ""
    last = touched[-1]
    lo_last, _ = bounds[last]
    runs[last].text = runs[last].text[max(0, raw_end - lo_last):]
    return True
