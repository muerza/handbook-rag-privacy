"""LLM access behind one small interface.

- Mock (default): deterministic, no network. It counts its calls, so tests
  can prove that a blocked question never reached it.
- Real provider (optional): used only when LLM_PROVIDER is set and a key
  is present. It only ever receives redacted context.

TODO: implement.
"""

from typing import Protocol

from src.schemas import Chunk


class LLM(Protocol):
    """What the pipeline needs from any LLM, mock or real."""

    call_count: int

    def generate(self, question: str, chunks: list[Chunk]) -> str:
        """Answer the question using only the given chunks as context."""
        ...


def get_llm() -> LLM:
    """Return the mock LLM by default, or the real provider set in LLM_PROVIDER."""
    raise NotImplementedError("get_llm: owned by rag-builder, see SPEC.md 5.1")
