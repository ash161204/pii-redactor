# Multi-stage: the spaCy model is ~13 MB and its download is the slowest and
# flakiest step, so it is baked into an earlier layer that Docker caches. Code
# changes then rebuild in seconds instead of re-downloading the model.
FROM python:3.11-slim AS deps

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt requirements-service.txt ./
RUN pip install --no-cache-dir -r requirements-service.txt \
 && python -m spacy download en_core_web_sm

# ---------------------------------------------------------------------------
FROM deps AS runtime

# Run as a non-root user. This container processes documents containing
# personal data; a container escape should not land on root.
RUN useradd --create-home --uid 10001 redactor

COPY --chown=redactor:redactor src/ ./src/
COPY --chown=redactor:redactor configs/ ./configs/
COPY --chown=redactor:redactor prompts/ ./prompts/
COPY --chown=redactor:redactor pyproject.toml README.md ./

RUN pip install --no-cache-dir --no-deps -e .

USER redactor

ENV PYTHONPATH=/app/src \
    PORT=8000 \
    PII_LOG_LEVEL=INFO \
    PII_ADJUDICATOR_PROVIDER=null

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request,os,sys; \
sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\",8000)}/health', timeout=4).status==200 else 1)"

# Single worker by default: spaCy holds the model in memory and each worker is
# a full copy. Scale with replicas, not workers.
CMD ["sh", "-c", "uvicorn piiredact.service.api:app --host 0.0.0.0 --port ${PORT} --workers 1"]
