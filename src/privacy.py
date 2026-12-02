"""Privacy layer. Runs locally: no network, no LLM.

Two responsibilities (SPEC.md, section 6):
1. Guard: decide whether a question asks for Social Security Numbers.
   A pure function of the question text.
2. Redaction: mask sensitive number patterns in text.
   Used at ingestion and again on retrieved text.

Never log or return the matched value.

TODO: implement. Tests first (tests/test_privacy.py).
"""

from src.schemas import GuardResult


def check_question(question: str) -> GuardResult:
    """Decide whether a question asks for Social Security Numbers (SPEC.md, 6.2, rules 1 to 3)."""
    raise NotImplementedError("check_question: owned by privacy-engineer, see SPEC.md 6.2")


def redact(text: str) -> str:
    """Mask SSN-shaped and card-number-shaped strings (SPEC.md, 6.2, rule 4)."""
    raise NotImplementedError("redact: owned by privacy-engineer, see SPEC.md 6.2")
