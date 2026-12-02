"""End-to-end answer flow. The order is the security property.

    role and question validated
    question -> privacy guard -> blocked? return the refusal and stop
             -> redact the question (the raw text is not used past the guard)
             -> retrieve      -> nothing relevant? "I do not know" and stop
             -> redact chunks -> LLM with the grounding prompt -> redact the reply -> answer + sources
    Chunks and reply both get the SSN and card rules, then the coarse digit-run rule.

See SPEC.md, section 4, "QUERY", and 6.2 rules 7 and 8.
"""

import logging
from dataclasses import replace

from src.config import settings
from src.llm import GROUNDING_SYSTEM_PROMPT, get_llm
from src.privacy import REFUSAL_MESSAGE, check_question, redact, redact_digit_runs
from src.retriever import retrieve
from src.schemas import Answer, Chunk

I_DO_NOT_KNOW = "I do not know."

# Caps the text sent to the embedder and, later, to a paid LLM. A handbook question fits easily.
MAX_QUESTION_CHARS = 2000

# Exact match only: no case folding or trimming, so a role string cannot smuggle extra text (SPEC.md 6.2 rule 8).
ALLOWED_ROLES = frozenset({settings.DEFAULT_ROLE, settings.ADMIN_ROLE})

logger = logging.getLogger(__name__)


def _validate_role(role: str) -> None:
    if role not in ALLOWED_ROLES:
        # The value is not echoed: it is user input and could carry anything.
        raise ValueError(f"Unknown role. Use one of: {', '.join(sorted(ALLOWED_ROLES))}.")


def _validate_question(question: str) -> None:
    if not question.strip():
        raise ValueError("The question is empty. Ask something about the handbook.")
    if len(question) > MAX_QUESTION_CHARS:
        raise ValueError(
            f"The question is too long ({len(question)} characters, max {MAX_QUESTION_CHARS}). Shorten it."
        )


def _redact_text(text: str) -> str:
    """SSN and card rules, then the coarse digit-run rule, which does not share their regex (SPEC.md 6.2 rule 7)."""
    return redact_digit_runs(redact(text))


def _redact_chunks(chunks: list[Chunk]) -> list[Chunk]:
    """Second lock: ingestion already redacted. This covers what it missed, in the LLM context and in Answer.sources."""
    return [replace(chunk, text=_redact_text(chunk.text)) for chunk in chunks]


def _log_decision(decision: str, role: str, sources: int, llm_calls: int) -> None:
    # Never log the question: even redacted, it is user text. The role is already validated.
    logger.info("pipeline decision=%s role=%s sources=%d llm_calls=%d", decision, role, sources, llm_calls)


def answer(question: str, role: str = settings.DEFAULT_ROLE) -> Answer:
    """Run the guard, then retrieval, redaction and the LLM, in that order (SPEC.md 4)."""
    _validate_role(role)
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
    reply = llm.generate(system_prompt=GROUNDING_SYSTEM_PROMPT, question=safe_question, chunks=safe_chunks)
    llm_calls = llm.call_count - calls_before
    _log_decision("ANSWER", role, sources=len(safe_chunks), llm_calls=llm_calls)
    # Third lock on the way out: a real LLM could echo or invent a value.
    return Answer(text=_redact_text(reply), sources=safe_chunks, guard=guard, llm_calls=llm_calls)
