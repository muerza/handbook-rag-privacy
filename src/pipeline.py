"""End-to-end answer flow. The order is the security property.

    question -> privacy guard -> blocked? return the refusal and stop
             -> redact the question (the raw text is not used past the guard)
             -> retrieve      -> nothing relevant? "I do not know" and stop
             -> redact chunks -> LLM -> redact the reply -> answer + sources

See SPEC.md, section 4, "QUERY".
"""

import logging
from dataclasses import replace

from src.config import settings
from src.llm import get_llm
from src.privacy import REFUSAL_MESSAGE, check_question, redact
from src.retriever import retrieve
from src.schemas import Answer, Chunk

I_DO_NOT_KNOW = "I do not know."

# Caps the text sent to the embedder and, later, to a paid LLM. A handbook question fits easily.
MAX_QUESTION_CHARS = 2000

logger = logging.getLogger(__name__)


def _validate_question(question: str) -> None:
    if not question.strip():
        raise ValueError("The question is empty. Ask something about the handbook.")
    if len(question) > MAX_QUESTION_CHARS:
        raise ValueError(
            f"The question is too long ({len(question)} characters, max {MAX_QUESTION_CHARS}). Shorten it."
        )


def _redact_chunks(chunks: list[Chunk]) -> list[Chunk]:
    """Second lock: ingestion already redacted, this covers anything that pass missed."""
    return [replace(chunk, text=redact(chunk.text)) for chunk in chunks]


def _log_decision(decision: str, role: str, sources: int, llm_calls: int) -> None:
    # Never log the question: even redacted, it is user text.
    logger.info("pipeline decision=%s role=%s sources=%d llm_calls=%d", decision, role, sources, llm_calls)


def answer(question: str, role: str = settings.DEFAULT_ROLE) -> Answer:
    """Run the guard, then retrieval, redaction and the LLM, in that order (SPEC.md 4)."""
    _validate_question(question)

    guard = check_question(question)
    if guard.blocked:
        _log_decision("BLOCK", role, sources=0, llm_calls=0)
        return Answer(text=REFUSAL_MESSAGE, sources=[], guard=guard, llm_calls=0)

    safe_question = redact(question)
    chunks = retrieve(safe_question, role, settings.DEFAULT_TOP_K)
    if not chunks:
        _log_decision("NO_CONTEXT", role, sources=0, llm_calls=0)
        return Answer(text=I_DO_NOT_KNOW, sources=[], guard=guard, llm_calls=0)

    safe_chunks = _redact_chunks(chunks)
    llm = get_llm()
    calls_before = llm.call_count
    # Third lock on the way out: a real LLM could echo or invent an SSN-shaped value.
    reply = redact(llm.generate(safe_question, safe_chunks))
    llm_calls = llm.call_count - calls_before
    _log_decision("ANSWER", role, sources=len(safe_chunks), llm_calls=llm_calls)
    return Answer(text=reply, sources=safe_chunks, guard=guard, llm_calls=llm_calls)
