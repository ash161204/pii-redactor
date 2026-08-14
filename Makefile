# Convenience targets. Everything here is a thin wrapper over the CLI so there
# is exactly one code path, whether a reviewer runs make or python -m.

PY ?= python3
DOC ?= data/input/red_herring_prospectus.docx
export PYTHONPATH := src

.PHONY: help install install-dev model fixture gt redact dry inspect eval eval-strict \
        ablate test test-all lint typecheck serve docker-build docker-run submission clean all

help:
	@grep -E '^[a-zA-Z-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

install: ## install runtime dependencies
	$(PY) -m pip install -r requirements.txt
	$(MAKE) model

install-dev: ## install everything including test and service extras
	$(PY) -m pip install -r requirements-dev.txt
	$(MAKE) model

model: ## download the spaCy English model
	$(PY) -m spacy download en_core_web_sm

fixture: ## rebuild the .docx fixture from the markdown copy of the RHP
	$(PY) scripts/build_docx_from_markdown.py \
		data/input/red_herring_prospectus.md data/input/red_herring_prospectus.docx

gt: ## rebuild ground truth from the curated lexicon
	$(PY) scripts/build_ground_truth.py $(DOC)

gt-audit: ## list detections missing from ground truth, for adjudication
	$(PY) scripts/build_ground_truth.py $(DOC) --audit

redact: ## redact the supplied RHP
	$(PY) -m piiredact.cli redact $(DOC) --log-format human

dry: ## analyse without writing a redacted file
	$(PY) -m piiredact.cli redact $(DOC) --dry-run --log-format human

inspect: ## show what would be redacted, values masked
	$(PY) -m piiredact.cli inspect $(DOC)

eval: ## evaluate and enforce quality gates (non-zero exit on regression)
	$(PY) -m piiredact.cli evaluate $(DOC) --split all \
		--json-out evals/reports/eval_all.json \
		--markdown-out evals/reports/eval_all.md

eval-splits: ## evaluate dev and held-out test separately
	$(PY) -m piiredact.cli evaluate $(DOC) --split dev \
		--markdown-out evals/reports/eval_dev.md
	$(PY) -m piiredact.cli evaluate $(DOC) --split test \
		--markdown-out evals/reports/eval_test.md

eval-strict: ## evaluate with exact-offset matching
	$(PY) -m piiredact.cli evaluate $(DOC) --split all --match-mode strict \
		--markdown-out evals/reports/eval_all_strict.md

ablate: ## measure each architectural layer's contribution
	$(PY) -m piiredact.cli ablate $(DOC) --markdown-out evals/reports/ablation.md

test: ## fast unit tests
	$(PY) -m pytest tests/ -q -m "not slow"

test-all: ## including full-document integration tests (~2 min)
	$(PY) -m pytest tests/ -q

lint:
	$(PY) -m ruff check src/ tests/ scripts/

typecheck:
	$(PY) -m mypy src/piiredact --ignore-missing-imports

serve: ## run the HTTP service locally
	$(PY) -m uvicorn piiredact.service.api:app --reload --port 8000

docker-build:
	docker build -t pii-redactor .

docker-run:
	docker run --rm -p 8000:8000 -e PII_PSEUDONYM_SEED=local-dev pii-redactor

submission: ## regenerate every submission artifact from scratch
	$(MAKE) gt
	$(PY) -m piiredact.cli redact $(DOC) \
		-o submission/redacted_red_herring_prospectus.docx --log-format human
	$(MAKE) eval eval-splits eval-strict ablate
	@echo "submission artifacts refreshed in submission/ and evals/reports/"

all: test eval ## what CI runs

clean:
	rm -rf data/output/* .pytest_cache .ruff_cache .mypy_cache
	find . -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
