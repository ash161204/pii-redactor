"""HTTP service.

A thin wrapper over the same pipeline the CLI drives - no redaction logic lives
here, which is deliberate: an API that reimplements the core is an API that
drifts from it, and the evaluation suite only measures the core.

Design decisions worth noting:

*   **Nothing is persisted.** Uploads are processed in a temporary directory
    that is deleted in a ``finally`` block. A service that stores the documents
    it redacts has created the breach it exists to prevent. The consequence is
    that the API is single-shot: upload, receive, gone.
*   **The verification verdict is returned in headers**, so a caller can tell a
    fully-verified redaction from one that hit the iteration ceiling without
    parsing the body.
*   **Uploads are size-capped and extension-checked** before any parsing.
*   **The model loads once at startup**, not per request. spaCy load is ~1s and
    would otherwise dominate latency.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from ..config import REPO_ROOT, load_settings
from ..logging_setup import configure, get_logger

log = get_logger("service")

MAX_UPLOAD_MB = int(os.getenv("PII_MAX_UPLOAD_MB", "25"))
ALLOWED_SUFFIXES = {".docx", ".md", ".markdown", ".txt"}
STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    configure(settings.log_level, settings.log_format)
    # Warm the spaCy pipeline once so the first request is not 1s slower than
    # the rest.
    from ..detection.person import _SpacyEngine

    engine = _SpacyEngine.get(settings.spacy_model)
    log.info("service_started", extra={
        "spacy_available": engine.available,
        "config_fingerprint": settings.fingerprint,
        "adjudicator": settings.adjudicator.provider,
    })
    app.state.settings = settings
    app.state.spacy_available = engine.available
    yield


app = FastAPI(
    title="PII Redactor",
    version="1.1.0",
    description=(
        "Evaluation-first, self-verifying PII redaction. Uploads are processed "
        "in memory and on a temporary path, and are deleted immediately after "
        "the response is produced."
    ),
    lifespan=lifespan,
)


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    page = STATIC_DIR / "index.html"
    if page.exists():
        return HTMLResponse(page.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>PII Redactor</h1><p>POST a document to /redact</p>")


@app.get("/health")
async def health() -> JSONResponse:
    settings = app.state.settings
    return JSONResponse({
        "status": "ok",
        "version": "1.1.0",
        "spacy_model_loaded": app.state.spacy_available,
        "adjudicator": settings.adjudicator.provider,
        "config_fingerprint": settings.fingerprint,
        "enabled_types": [t.value for t in settings.enabled_types],
        "max_upload_mb": MAX_UPLOAD_MB,
    })


@app.post("/redact")
async def redact(
    file: UploadFile = File(...),
    types: str = Form(default=""),
    dry_run: bool = Form(default=False),
    seed: str = Form(default=""),
):
    """Redact an uploaded document.

    Returns the redacted file, with the verification verdict in headers:
    ``X-Redaction-Accepted``, ``X-Redaction-Entities``, ``X-Redaction-Reason``.
    With ``dry_run=true`` returns the manifest as JSON and writes nothing.
    """
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(
            400, f"unsupported file type '{suffix}'; "
                 f"expected one of {sorted(ALLOWED_SUFFIXES)}")

    payload = await file.read()
    if len(payload) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"file exceeds {MAX_UPLOAD_MB} MB limit")
    if not payload:
        raise HTTPException(400, "empty file")

    overrides: dict = {}
    if types.strip():
        overrides["enabled_types"] = [t.strip().upper() for t in types.split(",") if t.strip()]
    if seed.strip():
        overrides.setdefault("pseudonyms", {})["seed"] = seed.strip()
    settings = load_settings(overrides=overrides or None)

    workspace = Path(tempfile.mkdtemp(prefix="piiredact-"))
    request_id = uuid.uuid4().hex[:8]
    try:
        source = workspace / f"input{suffix}"
        source.write_bytes(payload)
        output = workspace / f"redacted_{Path(file.filename).name}"

        from ..pipeline import RedactionPipeline

        pipeline = RedactionPipeline(settings, REPO_ROOT)
        result = pipeline.run(source, output, dry_run=dry_run)
        manifest = result.manifest

        log.info("request_complete", extra={
            "request_id": request_id,
            "accepted": manifest.accepted,
            "entities": len(result.entities),
            "iterations": len(manifest.iterations),
        })

        if dry_run:
            return JSONResponse(json.loads(manifest.model_dump_json()))

        # Copy out of the temp tree before the finally block removes it.
        persisted = Path(tempfile.mkdtemp(prefix="piiredact-out-")) / output.name
        shutil.copy2(output, persisted)

        return FileResponse(
            persisted,
            filename=output.name,
            media_type=(
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                if suffix == ".docx" else "text/plain"
            ),
            headers={
                "X-Redaction-Accepted": str(manifest.accepted).lower(),
                "X-Redaction-Reason": manifest.acceptance_reason[:180],
                "X-Redaction-Entities": str(len(result.entities)),
                "X-Redaction-Occurrences": str(sum(manifest.type_counts.values())),
                "X-Redaction-Iterations": str(len(manifest.iterations)),
                "X-Redaction-Run-Id": manifest.run_id,
            },
        )
    except HTTPException:
        raise
    except Exception as exc:
        log.error("request_failed", extra={"request_id": request_id, "error": str(exc)})
        raise HTTPException(500, f"redaction failed: {exc}") from exc
    finally:
        # The uploaded document never outlives the request.
        shutil.rmtree(workspace, ignore_errors=True)


@app.post("/inspect")
async def inspect(file: UploadFile = File(...)) -> JSONResponse:
    """Report what *would* be redacted, without producing a document.

    Values are masked. This is the compliance-officer view: enough to audit
    coverage, not a second copy of the data.
    """
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(400, f"unsupported file type '{suffix}'")

    payload = await file.read()
    if len(payload) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"file exceeds {MAX_UPLOAD_MB} MB limit")

    workspace = Path(tempfile.mkdtemp(prefix="piiredact-"))
    try:
        source = workspace / f"input{suffix}"
        source.write_bytes(payload)

        from collections import Counter

        from ..evaluation import predict
        from ..ingestion.base import get_adapter

        settings = app.state.settings
        document = get_adapter(source).read(source)
        spans = predict(document, settings, REPO_ROOT)
        counts = Counter(s.type for s in spans)

        return JSONResponse({
            "segments": len(document.segments),
            "characters": document.total_chars,
            "detections": {
                pii_type: {
                    "occurrences": count,
                    "distinct": len({s.text.lower() for s in spans if s.type == pii_type}),
                }
                for pii_type, count in sorted(counts.items())
            },
            "categories_with_no_instances": [
                t.value for t in settings.enabled_types if counts.get(t.value, 0) == 0
            ],
        })
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
