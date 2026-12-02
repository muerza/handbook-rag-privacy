"""Central settings, read from environment variables.

Nothing else in the project reads os.environ directly.
Values and reasons come from SPEC.md, section 5.
"""

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _env_str(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _env_path(name: str, default: Path) -> Path:
    return Path(os.environ.get(name, str(default)))


def _env_float(name: str, default: float) -> float:
    raw_value = os.environ.get(name)
    if raw_value is None:
        return default
    try:
        return float(raw_value)
    except ValueError as error:
        raise ValueError(f"{name} must be a number, got {raw_value!r}. Fix the variable or unset it.") from error


@dataclass(frozen=True)
class Settings:
    """All tunable values of the RAG pipeline."""

    # Files
    PDF_PATH: Path
    CHROMA_DIR: Path
    COLLECTION_NAME: str

    # Embeddings (local, no network at query time)
    EMBEDDING_MODEL: str
    FASTEMBED_CACHE_DIR: Path | None

    # Chunking (SPEC.md 5, "Chunk size and overlap")
    CHUNK_SIZE: int
    CHUNK_OVERLAP: int

    # Retrieval (SPEC.md 5, "Retrieval and top-k")
    CANDIDATES: int
    DEFAULT_TOP_K: int
    MMR_LAMBDA: float

    # Calibrated on 2026-12-02 with two groups of 5 questions. Scores and
    # reasoning: SPEC.md section 5 ("Threshold calibration"). Margins are thin
    # (about 0.01 on each side), so recalibrate if chunking or the embedding
    # model changes.
    RELEVANCE_THRESHOLD: float

    # Roles and restricted sections (SPEC.md S2)
    DEFAULT_ROLE: str
    ADMIN_ROLE: str
    RESTRICTED_SECTION_NUMBERS: tuple[str, ...]

    # LLM
    LLM_PROVIDER: str


def load_settings() -> Settings:
    """Build Settings from the environment, falling back to the defaults."""
    cache_dir_raw = os.environ.get("FASTEMBED_CACHE_PATH")
    return Settings(
        PDF_PATH=_env_path("PDF_PATH", PROJECT_ROOT / "data" / "handbook.pdf"),
        CHROMA_DIR=_env_path("CHROMA_DIR", PROJECT_ROOT / "chroma_db"),
        COLLECTION_NAME=_env_str("COLLECTION_NAME", "handbook"),
        EMBEDDING_MODEL=_env_str("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"),
        FASTEMBED_CACHE_DIR=Path(cache_dir_raw) if cache_dir_raw else None,
        CHUNK_SIZE=800,
        CHUNK_OVERLAP=100,
        CANDIDATES=20,
        DEFAULT_TOP_K=4,
        MMR_LAMBDA=0.5,
        RELEVANCE_THRESHOLD=_env_float("RELEVANCE_THRESHOLD", 0.575),
        DEFAULT_ROLE="employee",
        ADMIN_ROLE="admin",
        RESTRICTED_SECTION_NUMBERS=("3",),
        LLM_PROVIDER=_env_str("LLM_PROVIDER", "mock").lower(),
    )


settings = load_settings()
