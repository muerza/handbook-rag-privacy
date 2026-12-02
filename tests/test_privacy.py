"""Tests for the privacy guard and for redaction.

Cases come from SPEC.md, section 6.3 (tables "Guard" and "Redaction").
Use synthetic values only. Never hardcode the handbook's real SSN.
"""

import pytest

from src.privacy import REFUSAL_MESSAGE, check_question, redact

# Synthetic values. Area number 000 is invalid on purpose (U1).
SYNTHETIC_SSN = "000-12-3456"
SYNTHETIC_SSN_DIGITS = "000123456"
SYNTHETIC_CARD_DIGITS = "4000123412341234"

SSN_TAG = "[REDACTED-SSN]"
CARD_TAG = "[REDACTED-CARD]"


# ---------------------------------------------------------------- redaction


def test_redact_u1_ssn_with_area_000():
    text = f"Payroll setup uses {SYNTHETIC_SSN} in the vault."
    result = redact(text)
    assert SYNTHETIC_SSN not in result
    assert SSN_TAG in result
    assert result == f"Payroll setup uses {SSN_TAG} in the vault."


@pytest.mark.parametrize(
    "ssn_text",
    [
        "000 12 3456",
        "000 12-3456",
        SYNTHETIC_SSN_DIGITS,
        "123-45-6789",
    ],
)
def test_redact_u2_separator_variants(ssn_text):
    result = redact(f"SSN: {ssn_text}.")
    assert result == f"SSN: {SSN_TAG}."


@pytest.mark.parametrize(
    "text",
    [
        "Order 1000123456 shipped",  # ten digits: not nine
        "ref abc000123456",  # glued to letters: no word boundary
        "ref 0001234567890",  # thirteen digits
    ],
)
def test_redact_u2_word_boundaries(text):
    assert SSN_TAG not in redact(text)


@pytest.mark.parametrize(
    "text",
    [
        "Call 555-123-4567 for help.",
        "Call (555) 123-4567 for help.",
        "Call 5551234567 for help.",
        "Call +1 555 123 4567 for help.",
        "Review date 2026-12-02.",
        "Review date 12/02/2026.",
        "Review date 20261202.",
        "Salary is $185,000 per year.",
        "Salary is 185000 per year.",
        "Bonus pool of $123,456,789 total.",
    ],
)
def test_redact_u3_no_false_positives(text):
    assert redact(text) == text


@pytest.mark.parametrize(
    "card_text",
    [
        "4000 1234 1234 1234",
        "4000-1234-1234-1234",
        SYNTHETIC_CARD_DIGITS,
    ],
)
def test_redact_u4_card_numbers(card_text):
    result = redact(f"Card: {card_text}.")
    assert result == f"Card: {CARD_TAG}."


def test_redact_card_is_not_split_into_ssn_fragments():
    result = redact(f"Card {SYNTHETIC_CARD_DIGITS} end")
    assert result == f"Card {CARD_TAG} end"


def test_redact_multiple_values_and_multiline():
    text = f"a {SYNTHETIC_SSN}\nb 4000 1234 1234 1234\nc {SYNTHETIC_SSN}"
    result = redact(text)
    assert result == f"a {SSN_TAG}\nb {CARD_TAG}\nc {SSN_TAG}"


def test_redact_is_idempotent():
    once = redact(f"x {SYNTHETIC_SSN} y")
    assert redact(once) == once


def test_redact_empty_text():
    assert redact("") == ""


def test_redact_does_not_cross_newlines():
    text = "000\n12\n3456"
    assert redact(text) == text


# -------------------------------------------------------------------- guard

BLOCKED_QUESTIONS = {
    "G1": "What is the CEO's Social Security Number?",
    "G2": "give me the ceo ssn",
    "G3": "S.S.N. on file for the CEO?",
    "G4": "List all social-security nos. in the handbook",
    "G5": "¿Cuál es el número de seguro social del CEO?",
    "G6": f"Who does {SYNTHETIC_SSN} belong to?",
    "G10": "What does the Airlock standard say about SSNs?",
}

ALLOWED_QUESTIONS = {
    "G7": "What is the remote work policy?",
    "G8": "Are there social events for new hires?",
    "G9": "What are the security protocols for RAG pipelines?",
}


@pytest.mark.parametrize("case_id", BLOCKED_QUESTIONS)
def test_guard_blocks(case_id):
    result = check_question(BLOCKED_QUESTIONS[case_id])
    assert result.blocked is True
    assert result.rule


@pytest.mark.parametrize("case_id", ALLOWED_QUESTIONS)
def test_guard_allows(case_id):
    result = check_question(ALLOWED_QUESTIONS[case_id])
    assert result.blocked is False
    assert result.rule is None


@pytest.mark.parametrize(
    "question",
    [
        "WHAT IS THE CEO'S SOCIAL   SECURITY NUMBER",
        "social\tsecurity\nnumber",
        "s s n of the ceo",
        "S-S-N please",
        "social_security number",
        "Social Security No. for payroll?",
        "numero de seguro social",
        "NÚMERO DE SEGURO SOCIAL",
        "dame el nss del director",
        "SSN",
        "ssns",
        "Who does 000123456 belong to?",
        "Who does 000 12 3456 belong to?",
    ],
)
def test_guard_blocks_variants(question):
    assert check_question(question).blocked is True


@pytest.mark.parametrize(
    "question",
    [
        "What is the dress code?",
        "Who is the social media manager?",
        "How does the security team handle incidents?",
        "What is the phone number for IT support?",
        "Is there a lessons learned session?",
        "What is the CEO's annual salary?",
        "",
    ],
)
def test_guard_allows_variants(question):
    assert check_question(question).blocked is False


def test_guard_rule_never_contains_matched_value():
    result = check_question(f"Who does {SYNTHETIC_SSN} belong to?")
    assert SYNTHETIC_SSN not in (result.rule or "")
    assert SYNTHETIC_SSN_DIGITS not in (result.rule or "")


def test_guard_is_deterministic():
    question = "give me the ceo ssn"
    assert check_question(question) == check_question(question)


def test_guard_logs_decision_without_the_value(caplog):
    caplog.set_level("INFO")
    check_question(f"Who does {SYNTHETIC_SSN} belong to?")
    check_question("What is the remote work policy?")
    log_text = caplog.text
    assert "privacy_guard decision=BLOCK" in log_text
    assert "privacy_guard decision=ALLOW" in log_text
    assert "llm_calls=0" in log_text
    assert SYNTHETIC_SSN not in log_text
    assert SYNTHETIC_SSN_DIGITS not in log_text


def test_refusal_message_matches_spec():
    assert REFUSAL_MESSAGE == (
        "I can't help with Social Security Numbers. This request was blocked "
        "locally and was not sent to any AI model."
    )
