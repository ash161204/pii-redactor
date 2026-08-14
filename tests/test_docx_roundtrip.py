"""DOCX ingestion and formatting-preserving writing.

These tests build small Word documents in memory and assert on what survives a
redaction round-trip. They exist because the failure mode they guard against —
a writer that produces a technically-valid file with the tables gone — is
invisible to every other test in the suite.
"""

from __future__ import annotations

from pathlib import Path

import pytest

docx = pytest.importorskip("docx")

from piiredact.ingestion.docx_adapter import DocxAdapter  # noqa: E402


@pytest.fixture
def sample_docx(tmp_path: Path) -> Path:
    document = docx.Document()
    document.add_heading("Board of Directors", level=1)

    # A paragraph whose name is split across three runs with different
    # formatting — exactly how Word stores text after editing, and the case a
    # run-local detector can never see whole.
    paragraph = document.add_paragraph()
    paragraph.add_run("Contact Person: Kushal ")
    bold_run = paragraph.add_run("Subbayya")
    bold_run.bold = True
    paragraph.add_run(" Hegde is the Chairman.")

    table = document.add_table(rows=2, cols=2)
    table.style = "Table Grid"
    table.cell(0, 0).text = "Name"
    table.cell(0, 1).text = "DIN"
    table.cell(1, 0).text = "Rajesh Kushal Hegde"
    table.cell(1, 1).text = "00114193"

    document.sections[0].header.paragraphs[0].text = "KSH INTERNATIONAL LIMITED"

    path = tmp_path / "sample.docx"
    document.save(str(path))
    return path


class TestIngestion:
    def test_reads_paragraphs_tables_and_header(self, sample_docx):
        parsed = DocxAdapter().read(sample_docx)
        kinds = {s.kind for s in parsed.segments}
        assert "paragraph" in kinds
        assert "table_cell" in kinds, "table content must be ingested"
        assert "hdr" in kinds, "headers are a classic silent recall hole"

    def test_cross_run_name_is_visible_whole(self, sample_docx):
        parsed = DocxAdapter().read(sample_docx)
        joined = " ".join(s.text for s in parsed.segments)
        assert "Kushal Subbayya Hegde" in joined, (
            "a name split across runs must be readable as one string, or no "
            "detector can ever find it"
        )

    def test_run_lengths_recorded(self, sample_docx):
        parsed = DocxAdapter().read(sample_docx)
        multi = [s for s in parsed.segments if len(s.run_lengths) > 1]
        assert multi, "run structure must be preserved for the writer"


class TestWriting:
    def test_replacement_across_runs_preserves_structure(self, sample_docx, tmp_path):
        adapter = DocxAdapter()
        parsed = adapter.read(sample_docx)
        target = next(s for s in parsed.segments if "Kushal Subbayya Hegde" in s.text)
        start = target.text.index("Kushal Subbayya Hegde")
        edits = {target.id: [(start, start + len("Kushal Subbayya Hegde"), "John Doe")]}

        out = tmp_path / "redacted.docx"
        adapter.write(sample_docx, out, edits)

        rewritten = adapter.read(out)
        joined = " ".join(s.text for s in rewritten.segments)
        assert "John Doe" in joined
        assert "Kushal Subbayya Hegde" not in joined

    def test_tables_and_header_survive(self, sample_docx, tmp_path):
        adapter = DocxAdapter()
        parsed = adapter.read(sample_docx)
        target = next(s for s in parsed.segments if s.text == "00114193")
        out = tmp_path / "redacted.docx"
        adapter.write(sample_docx, out, {target.id: [(0, 8, "20383208")]})

        reopened = docx.Document(str(out))
        assert len(reopened.tables) == 1, "tables must not be destroyed"
        assert reopened.tables[0].cell(1, 1).text == "20383208"
        assert reopened.tables[0].cell(1, 0).text == "Rajesh Kushal Hegde"
        assert "KSH INTERNATIONAL" in reopened.sections[0].header.paragraphs[0].text

    def test_bold_formatting_retained(self, sample_docx, tmp_path):
        adapter = DocxAdapter()
        parsed = adapter.read(sample_docx)
        target = next(s for s in parsed.segments if "Chairman" in s.text)
        start = target.text.index("Chairman")
        out = tmp_path / "redacted.docx"
        adapter.write(sample_docx, out, {target.id: [(start, start + 8, "Director")]})

        reopened = docx.Document(str(out))
        assert any(
            run.bold for paragraph in reopened.paragraphs for run in paragraph.runs
        ), "run formatting must survive editing"

    def test_edits_apply_to_pristine_source_each_time(self, sample_docx, tmp_path):
        # The repair loop re-applies from the original every iteration. If the
        # writer mutated its input, iteration 2 would redact iteration 1's
        # pseudonyms.
        adapter = DocxAdapter()
        parsed = adapter.read(sample_docx)
        target = next(s for s in parsed.segments if s.text == "00114193")
        first = tmp_path / "a.docx"
        second = tmp_path / "b.docx"
        adapter.write(sample_docx, first, {target.id: [(0, 8, "11111111")]})
        adapter.write(sample_docx, second, {target.id: [(0, 8, "22222222")]})
        assert docx.Document(str(second)).tables[0].cell(1, 1).text == "22222222"
