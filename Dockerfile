# Handbook RAG: CLI image. CPU only, no API key, no network at run time.
# Pinned patch tag so the build does not drift. Verified to exist with
# `docker manifest inspect`; 3.13.18 is newer but its release date was not checked.
FROM python:3.13.17-slim-bookworm

# pip 26.0+ is needed for --uploaded-prior-to (SPEC.md section 5, seven-day rule).
ARG PIP_VERSION=26.1.2
ARG UPLOAD_CUTOFF=2026-11-25T00:00:00Z
ARG EMBEDDING_MODEL=BAAI/bge-small-en-v1.5

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    FASTEMBED_CACHE_PATH=/opt/fastembed_cache \
    PDF_PATH=/app/data/handbook.pdf \
    CHROMA_DIR=/app/chroma_db \
    LLM_PROVIDER=mock \
    ANONYMIZED_TELEMETRY=False

# Non-root user. Fixed UID so the named volume stays writable.
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/chroma_db /opt/fastembed_cache \
    && chown -R app:app /app /opt/fastembed_cache

WORKDIR /app

# Dependencies first: this layer is cached until requirements.txt changes.
COPY requirements.txt ./
RUN pip install "pip==${PIP_VERSION}" \
    && pip install --uploaded-prior-to "${UPLOAD_CUTOFF}" -r requirements.txt

# Embedding model downloaded at build time into FASTEMBED_CACHE_PATH, so queries
# need no network. This is the only step that touches the Hugging Face Hub.
RUN EMBEDDING_MODEL="${EMBEDDING_MODEL}" python -c "import os; from fastembed import TextEmbedding; list(TextEmbedding(model_name=os.environ['EMBEDDING_MODEL']).embed(['warm-up']))" \
    && chown -R app:app /opt/fastembed_cache

# From here on, nothing may reach the Hub.
ENV HF_HUB_OFFLINE=1

# The PDF is baked into the image: a fresh clone and the image always agree.
COPY --chown=app:app pyproject.toml ./
COPY --chown=app:app src ./src
COPY --chown=app:app tests ./tests
COPY --chown=app:app data ./data

USER app

ENTRYPOINT ["python", "-m", "src.cli"]
CMD ["--help"]
