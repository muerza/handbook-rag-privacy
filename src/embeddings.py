"""Local embeddings: our own LangChain `Embeddings` adapter on top of FastEmbed.

Why not langchain-community: it is marked as no longer maintained (SPEC.md 5).
No instruction prefix on questions (SPEC.md 5, "Decision: no instruction prefix").
"""

from fastembed import TextEmbedding
from langchain_core.embeddings import Embeddings

from src.config import settings


class FastEmbedAdapter(Embeddings):
    """Embeds documents and questions with a local FastEmbed model.

    `local_files_only=True` guarantees no network access (query time, Docker run).
    Use False only for the first ingestion, which may download the model once.
    """

    def __init__(self, local_files_only: bool = False) -> None:
        cache_dir = str(settings.FASTEMBED_CACHE_DIR) if settings.FASTEMBED_CACHE_DIR else None
        self._model = TextEmbedding(
            model_name=settings.EMBEDDING_MODEL,
            cache_dir=cache_dir,
            local_files_only=local_files_only,
        )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]
