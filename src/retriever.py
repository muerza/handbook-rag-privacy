"""Retrieval: question -> top-k relevant chunks from the local Chroma store.

Contract (SPEC.md, section 4, step 2, and section 5, "Retrieval and top-k"):
- Embed the question once (no prefix), search with scores, filtered by role.
- Drop candidates below the relevance threshold.
- MMR over the rest picks k chunks, so duplicates cannot flood the top-k.
- Returns an empty list when nothing is relevant enough.
- Local only: the embedding model loads with local_files_only=True.
- Never called for a blocked question. The privacy guard runs first.
"""

from functools import lru_cache

import numpy as np
from langchain_chroma import Chroma
from langchain_core.vectorstores.utils import maximal_marginal_relevance

from src.config import settings
from src.embeddings import FastEmbedAdapter
from src.ingest import open_vectorstore
from src.schemas import Chunk

UNRESTRICTED_FILTER = {"restricted": False}


@lru_cache(maxsize=1)
def _get_embeddings() -> FastEmbedAdapter:
    return FastEmbedAdapter(local_files_only=True)


@lru_cache(maxsize=1)
def _get_store() -> Chroma:
    if not settings.CHROMA_DIR.is_dir():
        raise FileNotFoundError(
            f"No vector store at {settings.CHROMA_DIR}. Run ingestion first: python -m src.cli ingest"
        )
    return open_vectorstore(_get_embeddings(), settings.CHROMA_DIR, settings.COLLECTION_NAME, create=False)


def _role_filter(role: str) -> dict | None:
    """Admins see everything. Any other role, known or not, sees unrestricted chunks only."""
    if role.strip().lower() == settings.ADMIN_ROLE:
        return None
    return UNRESTRICTED_FILTER


def retrieve(question: str, role: str, k: int) -> list[Chunk]:
    """Return up to k chunks the role may see, above the relevance threshold (SPEC.md, section 5)."""
    if k < 1:
        raise ValueError(f"k must be at least 1, got {k}.")

    embeddings = _get_embeddings()
    question_vector = embeddings.embed_query(question)
    # Despite its name, this Chroma method returns the cosine DISTANCE, not a relevance score.
    # Verified against a manual cosine on 2026-12-02. Relevance = cosine similarity = 1 - distance.
    candidates = _get_store().similarity_search_by_vector_with_relevance_scores(
        question_vector, k=settings.CANDIDATES, filter=_role_filter(role)
    )
    scored = [(doc, 1.0 - distance) for doc, distance in candidates]
    relevant = [(doc, score) for doc, score in scored if score >= settings.RELEVANCE_THRESHOLD]
    if not relevant:
        return []

    # Re-embedding up to CANDIDATES texts is the fallback named in SPEC.md 5: MMR needs their vectors.
    candidate_vectors = embeddings.embed_documents([doc.page_content for doc, _ in relevant])
    picked_indexes = maximal_marginal_relevance(
        np.array(question_vector),
        candidate_vectors,
        lambda_mult=settings.MMR_LAMBDA,
        k=min(k, len(relevant)),
    )
    return [
        Chunk(
            text=relevant[index][0].page_content,
            page=int(relevant[index][0].metadata["page"]),
            section=str(relevant[index][0].metadata["section"]),
            score=float(relevant[index][1]),
        )
        for index in picked_indexes
    ]
