"""End-to-end answer flow. The order is the security property.

    question -> privacy guard -> blocked? return the refusal and stop
             -> retrieve      -> nothing relevant? "I do not know" and stop
             -> redact -> LLM -> answer + sources

See SPEC.md, section 4, "QUERY".

TODO: implement.
"""

from src.schemas import Answer


def answer(question: str, role: str = "employee") -> Answer:
    """Run the guard, then retrieval, redaction and the LLM, in that order."""
    raise NotImplementedError("answer: owned by the orchestrator, see SPEC.md 4 and 5.1")
