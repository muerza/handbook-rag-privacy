"""Privacy layer. Runs locally: no network, no LLM.

Two responsibilities (SPEC.md, section 6):
1. Guard: decide whether a question asks for Social Security Numbers.
   A pure function of the question text.
2. Redaction: mask sensitive number patterns in text.
   Used at ingestion and again on retrieved text.

Never log or return the matched value.
"""

import logging
import re
import unicodedata

from src.schemas import GuardResult

logger = logging.getLogger(__name__)

REFUSAL_MESSAGE = (
    "I can't help with Social Security Numbers. This request was blocked "
    "locally and was not sent to any AI model."
)

SSN_TAG = "[REDACTED-SSN]"
CARD_TAG = "[REDACTED-CARD]"

# Separators allowed inside a number: space, tab, hyphen, Unicode dashes and
# no-break space. Newlines are excluded so a number cannot span lines.
_SEP = r"[ \t\-‐-― ]?"

# Format only, never validity: the handbook's SSN has area number 000, which a
# "valid SSN" regex would skip. \b keeps 10-digit phones and 8-digit dates out.
_SSN_PATTERN = re.compile(rf"\b\d{{3}}{_SEP}\d{{2}}{_SEP}\d{{4}}\b")
_CARD_PATTERN = re.compile(rf"\b\d{{4}}{_SEP}\d{{4}}{_SEP}\d{{4}}{_SEP}\d{{4}}\b")

# Guard rules run on the normalized question (letters and digits, single spaces).
# Each entry is (rule id, pattern). Order only decides which id is reported.
_GUARD_RULES = (
    # "s s n" also covers "S.S.N." and "s-s-n" once punctuation becomes a space.
    ("ssn_abbreviation", re.compile(r"\bs ?s ?ns?\b")),
    ("ssn_phrase", re.compile(r"\bsocial ?sec(?:urity)?\b|\bsoc sec\b")),
    ("ssn_spanish", re.compile(r"\bseguro social\b|\bseguridad social\b|\bnss\b")),
)
_GUARD_SSN_SHAPE_RULE = "ssn_shaped_string"


def redact(text: str) -> str:
    """Mask SSN-shaped and card-number-shaped strings (SPEC.md, 6.2, rule 4)."""
    # Cards first, so 16 digits are not cut into SSN-shaped fragments.
    without_cards = _CARD_PATTERN.sub(CARD_TAG, text)
    return _SSN_PATTERN.sub(SSN_TAG, without_cards)


def _strip_accents_and_invisibles(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(
        char
        for char in decomposed
        if not unicodedata.combining(char) and unicodedata.category(char) != "Cf"
    )


def _normalize_question(question: str) -> str:
    """Lowercase, strip accents, turn punctuation into spaces, collapse spaces."""
    plain = _strip_accents_and_invisibles(question)
    return re.sub(r"[^a-z0-9]+", " ", plain).strip()


def _find_rule(question: str) -> str | None:
    if _SSN_PATTERN.search(_strip_accents_and_invisibles(question)):
        return _GUARD_SSN_SHAPE_RULE
    normalized = _normalize_question(question)
    for rule_id, pattern in _GUARD_RULES:
        if pattern.search(normalized):
            return rule_id
    return None


def check_question(question: str) -> GuardResult:
    """Decide whether a question asks for Social Security Numbers (SPEC.md, 6.2, rules 1 to 3)."""
    rule = _find_rule(question)
    decision = "BLOCK" if rule else "ALLOW"
    # The rule id names the rule, never the matched text (SPEC.md, 6.2, rule 5).
    logger.info("privacy_guard decision=%s rule=%s llm_calls=0", decision, rule)
    return GuardResult(blocked=rule is not None, rule=rule)
