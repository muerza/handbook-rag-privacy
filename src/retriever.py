"""Retrieval: question -> top-k relevant chunks from the local Chroma store.

Contract (SPEC.md, section 4, step 2):
- Returns chunks with text, page, section and score.
- Returns an empty list when nothing is relevant enough.
- Never called for a blocked question. The privacy guard runs first.

TODO: implement.
"""

from src.schemas import Chunk


def retrieve(question: str, role: str, k: int) -> list[Chunk]:
    """Return up to k chunks the role may see, above the relevance threshold (SPEC.md, section 5)."""
    raise NotImplementedError("retrieve: owned by rag-builder, see SPEC.md 5 and 5.1")
