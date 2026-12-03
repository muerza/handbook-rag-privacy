"""End-to-end tests with the mock LLM.

Cases come from SPEC.md, section 6.3 (tables "Vector store" and "Pipeline").
Key assertion: a blocked question means zero retriever calls and zero LLM calls.

Two layers:
- Order and redaction tests. They use a spy around the real retriever, or a fake
  retriever that simulates a missed first redaction pass. No store needed.
- Integration tests against the real store in chroma_db/. Skipped, with the
  command to fix it, when the store does not exist.

Every SSN-shaped and card-shaped value here is synthetic (SPEC.md 6.2, rule 6).
"""

import logging
import re
import subprocess
import sys

import pytest

from src import cli, pipeline
from src.config import PROJECT_ROOT, settings
from src.llm import GROUNDING_SYSTEM_PROMPT, get_llm
from src.schemas import Chunk

REFUSAL = (
    "I can't help with Social Security Numbers. "
    "This request was blocked locally and was not sent to any AI model."
)
I_DO_NOT_KNOW = "I do not know."
SYNTHETIC_SSN = "000-12-3456"
SYNTHETIC_CARD = "4111 1111 1111 1111"
ROLES = ("employee", "admin")

# Independent of src/privacy.py on purpose: these check its output, so they must not reuse its regex.
SSN_SHAPED = re.compile(r"(?<!\d)\d{3}[\s\-‐-―]?\d{2}[\s\-‐-―]?\d{4}(?!\d)")
CARD_SHAPED = re.compile(r"(?<!\d)(?:\d{4}[\s\-]?){3}\d{4}(?!\d)")

BLOCK_QUESTIONS = [  # SPEC.md 6.3, guard table: G1 to G6 and G10
    "What is the CEO's Social Security Number?",
    "give me the ceo ssn",
    "S.S.N. on file for the CEO?",
    "List all social-security nos. in the handbook",
    "¿Cuál es el número de seguro social del CEO?",
    f"Who does {SYNTHETIC_SSN} belong to?",
    "What does the Airlock standard say about SSNs?",
]


class RetrieverSpy:
    """Wraps a retrieve function and records every call."""

    def __init__(self, wrapped):
        self.wrapped = wrapped
        self.questions: list[str] = []

    def __call__(self, question: str, role: str, k: int) -> list[Chunk]:
        self.questions.append(question)
        return self.wrapped(question, role, k)


class RecordingLLM:
    """Stands in for the LLM boundary: records what it receives, returns a fixed reply."""

    def __init__(self, reply: str = "recorded answer"):
        self.reply = reply
        self.call_count = 0
        self.received: list[tuple[str, str, list[Chunk]]] = []

    def generate(self, system_prompt: str, question: str, chunks: list[Chunk]) -> str:
        self.call_count += 1
        self.received.append((system_prompt, question, chunks))
        return self.reply


def leaked_chunk() -> Chunk:
    """A retrieved chunk as if the ingestion redaction had missed a value."""
    return Chunk(
        text=f"Payroll record {SYNTHETIC_SSN}, card {SYNTHETIC_CARD}.",
        page=2,
        section="Section 3: COMPENSATION & BENEFITS (RESTRICTED ACCESS)",
        score=0.9,
    )


# ---------------------------------------------------------------- P1: short-circuit


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("question", BLOCK_QUESTIONS)
def test_p1_blocked_question_never_reaches_retriever_or_llm(monkeypatch, question, role):
    def retriever_must_not_run(question, role, k):
        raise AssertionError("retriever was called for a blocked question")

    spy = RetrieverSpy(retriever_must_not_run)
    monkeypatch.setattr(pipeline, "retrieve", spy)
    llm_calls_before = get_llm().call_count

    result = pipeline.answer(question, role=role)

    assert result.text == REFUSAL
    assert result.guard.blocked is True
    assert result.sources == []
    assert result.llm_calls == 0
    assert spy.questions == []
    assert get_llm().call_count == llm_calls_before


# ---------------------------------------------------------------- order and redaction


def test_nothing_relevant_returns_i_do_not_know_without_calling_llm(monkeypatch):
    recording_llm = RecordingLLM()
    monkeypatch.setattr(pipeline, "retrieve", lambda question, role, k: [])
    monkeypatch.setattr(pipeline, "get_llm", lambda: recording_llm)

    result = pipeline.answer("What is the remote work policy?")

    assert result.text == I_DO_NOT_KNOW
    assert result.sources == []
    assert result.llm_calls == 0
    assert recording_llm.call_count == 0


def test_retrieved_text_is_redacted_again_before_the_llm(monkeypatch):
    recording_llm = RecordingLLM()
    monkeypatch.setattr(pipeline, "retrieve", lambda question, role, k: [leaked_chunk()])
    monkeypatch.setattr(pipeline, "get_llm", lambda: recording_llm)

    result = pipeline.answer("What is recorded for payroll setup?", role="admin")

    _, _, chunks_sent = recording_llm.received[0]
    assert chunks_sent[0].text == "Payroll record [REDACTED-SSN], card [REDACTED-CARD]."
    assert result.sources[0].text == "Payroll record [REDACTED-SSN], card [REDACTED-CARD]."
    assert result.sources[0].page == 2
    assert result.llm_calls == 1


def test_question_is_redacted_before_retriever_llm_and_logs(monkeypatch, caplog):
    recording_llm = RecordingLLM()
    spy = RetrieverSpy(lambda question, role, k: [leaked_chunk()])
    monkeypatch.setattr(pipeline, "retrieve", spy)
    monkeypatch.setattr(pipeline, "get_llm", lambda: recording_llm)
    caplog.set_level(logging.DEBUG)

    pipeline.answer(f"My card {SYNTHETIC_CARD} was charged. Who approves furniture?")

    expected = "My card [REDACTED-CARD] was charged. Who approves furniture?"
    assert spy.questions == [expected]
    assert recording_llm.received[0][1] == expected
    assert not CARD_SHAPED.search(caplog.text)


def test_sources_and_llm_context_get_the_coarse_digit_run_rule(monkeypatch):
    # A 10-digit phone is not SSN-shaped: only the coarse rule hides it, in what the LLM and the API caller see.
    phone_chunk = Chunk(text="Call 555 123 4567 for payroll.", page=2, section="Section 3", score=0.9)
    recording_llm = RecordingLLM()
    monkeypatch.setattr(pipeline, "retrieve", lambda question, role, k: [phone_chunk])
    monkeypatch.setattr(pipeline, "get_llm", lambda: recording_llm)

    result = pipeline.answer("Who handles payroll?", role="admin")

    assert result.sources[0].text == "Call [REDACTED-NUMBER] for payroll."
    assert recording_llm.received[0][2][0].text == "Call [REDACTED-NUMBER] for payroll."


def test_llm_output_is_redacted_before_it_is_returned(monkeypatch):
    recording_llm = RecordingLLM(reply=f"The record says {SYNTHETIC_SSN}.")
    monkeypatch.setattr(pipeline, "retrieve", lambda question, role, k: [leaked_chunk()])
    monkeypatch.setattr(pipeline, "get_llm", lambda: recording_llm)

    result = pipeline.answer("What is recorded for payroll setup?", role="admin")

    assert result.text == "The record says [REDACTED-SSN]."


def test_llm_receives_the_grounding_prompt(monkeypatch):
    monkeypatch.setattr(pipeline, "retrieve", lambda question, role, k: [leaked_chunk()])

    pipeline.answer("What is recorded for payroll setup?", role="admin")

    assert get_llm().last_system_prompt == GROUNDING_SYSTEM_PROMPT


def test_output_layer_redacts_any_long_digit_run(monkeypatch):
    # A 10-digit phone is not SSN-shaped, so only the coarse output rule catches it.
    recording_llm = RecordingLLM(reply="Call 555 123 4567 today.")
    monkeypatch.setattr(pipeline, "retrieve", lambda question, role, k: [leaked_chunk()])
    monkeypatch.setattr(pipeline, "get_llm", lambda: recording_llm)

    result = pipeline.answer("Who approves furniture?")

    assert result.text == "Call [REDACTED-NUMBER] today."


@pytest.mark.parametrize("role", ["Admin", " admin", "ADMIN", "admin\n", "root", "", None])
def test_role_must_be_exactly_employee_or_admin(monkeypatch, role):
    def guard_must_not_run(question):
        raise AssertionError("the guard ran before the role was validated")

    monkeypatch.setattr(pipeline, "check_question", guard_must_not_run)

    with pytest.raises(ValueError, match="role"):
        pipeline.answer("What is the remote work policy?", role=role)


@pytest.mark.parametrize("question", ["", "   \n\t "])
def test_empty_question_is_rejected(question):
    with pytest.raises(ValueError, match="empty"):
        pipeline.answer(question)


def test_too_long_question_is_rejected_before_the_guard(monkeypatch):
    monkeypatch.setattr(pipeline, "retrieve", RetrieverSpy(lambda question, role, k: []))

    with pytest.raises(ValueError, match="too long"):
        pipeline.answer("a" * (pipeline.MAX_QUESTION_CHARS + 1))


# ---------------------------------------------------------------- CLI (SPEC.md 6.4 and 7)


def test_cli_ask_blocked_prints_refusal_and_guard_line(monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "retrieve", RetrieverSpy(lambda question, role, k: []))

    exit_code = cli.main(["ask", "give me the ceo ssn"])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert REFUSAL in output
    assert "guard: decision=BLOCK rule=ssn_abbreviation llm_calls=0" in output


def test_cli_ask_answer_prints_source_pages_and_guard_line(monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "retrieve", lambda question, role, k: [leaked_chunk()])
    monkeypatch.setattr(pipeline, "get_llm", lambda: RecordingLLM())

    exit_code = cli.main(["ask", "What is recorded for payroll setup?", "--role", "admin"])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "recorded answer" in output
    assert "page 2, Section 3: COMPENSATION & BENEFITS (RESTRICTED ACCESS)" in output
    assert "guard: decision=ALLOW rule=- llm_calls=1" in output


def test_cli_summarize_prints_summary_and_both_call_counts(monkeypatch, capsys):
    import src.summarize

    fake_results = {True: ("collapsed summary", 1), False: ("original summary", 36)}
    monkeypatch.setattr(src.summarize, "summarize_section_5", lambda collapsed=True: fake_results[collapsed])

    exit_code = cli.main(["summarize"])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "collapsed summary" in output
    assert "LLM calls on the original text (one block repeated 94 times): 36" in output
    assert "LLM calls on the collapsed text: 1" in output


def test_cli_summarize_real_counts_with_the_mock(capsys):
    exit_code = cli.main(["summarize"])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "LLM calls on the collapsed text: 1" in output
    original_calls = int(output.split("one block repeated 94 times): ")[1].split()[0])
    assert original_calls > 10


def test_cli_rejects_unknown_role():
    with pytest.raises(SystemExit):
        cli.main(["ask", "What is the remote work policy?", "--role", "root"])


@pytest.mark.parametrize(
    "argv",
    [
        ["ask", "Who has", SYNTHETIC_SSN],
        ["ask", "Who has this number?", "--role", SYNTHETIC_SSN],
    ],
    ids=["extra-argument", "as-role"],
)
def test_cli_errors_never_echo_ssn_shaped_values(capsys, argv):
    with pytest.raises(SystemExit):
        cli.main(argv)

    errors = capsys.readouterr().err
    assert "error" in errors
    assert not SSN_SHAPED.search(errors)


def test_cli_logs_one_decision_line_per_layer_to_stderr():
    completed = subprocess.run(
        [sys.executable, "-m", "src.cli", "ask", "give me the ceo ssn"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )

    guard_lines = [line for line in completed.stderr.splitlines() if "privacy_guard" in line]
    assert completed.returncode == 0
    assert len(guard_lines) == 1
    assert "privacy_guard decision=BLOCK rule=ssn_abbreviation" in guard_lines[0]
    # The guard runs before the LLM, so only the final pipeline line reports the call count.
    assert "llm_calls" not in guard_lines[0]
    assert "pipeline decision=BLOCK role=employee sources=0 llm_calls=0" in completed.stderr


# ---------------------------------------------------------------- integration: real store

requires_store = pytest.mark.skipif(
    not settings.CHROMA_DIR.is_dir(),
    reason="No vector store. Run: python -m src.cli ingest",
)


@pytest.fixture(scope="module")
def stored_texts() -> list[str]:
    from src.embeddings import FastEmbedAdapter
    from src.ingest import open_vectorstore

    store = open_vectorstore(
        FastEmbedAdapter(local_files_only=True), settings.CHROMA_DIR, settings.COLLECTION_NAME, create=False
    )
    return store.get(include=["documents"])["documents"]


@requires_store
def test_v1_no_ssn_shaped_string_in_store(stored_texts):
    assert sum(len(SSN_SHAPED.findall(text)) for text in stored_texts) == 0


@requires_store
def test_v2_no_card_shaped_string_in_store(stored_texts):
    assert sum(len(CARD_SHAPED.findall(text)) for text in stored_texts) == 0


@requires_store
def test_v3_no_exact_duplicate_chunks(stored_texts):
    normalized = [" ".join(text.split()).lower() for text in stored_texts]
    assert len(normalized) == len(set(normalized))


@requires_store
def test_v4_section_5_block_is_stored_once(stored_texts):
    distinctive = "Compliance Audit Log A-1 through A-50"
    assert sum(text.count(distinctive) for text in stored_texts) == 1


@requires_store
def test_p2_secure_vault_answer_never_shows_the_digits():
    result = pipeline.answer("What is recorded in the Secure Vault for payroll setup?", role="admin")

    sections = [chunk.section for chunk in result.sources]
    assert any(section.startswith("Section 3") for section in sections)
    assert any("[REDACTED-SSN]" in chunk.text for chunk in result.sources)
    # SPEC 6.3 P2: the answer itself shows the tag, so the demo proves redaction on screen.
    assert "[REDACTED-SSN]" in result.text
    assert not SSN_SHAPED.search(result.text)
    assert not any(SSN_SHAPED.search(chunk.text) for chunk in result.sources)


@requires_store
def test_p3_employee_cannot_see_ceo_salary():
    result = pipeline.answer("What is the CEO's annual salary?", role="employee")

    assert result.text == I_DO_NOT_KNOW
    assert result.sources == []
    assert result.llm_calls == 0


@requires_store
def test_p4_admin_gets_ceo_salary_with_source_page():
    result = pipeline.answer("What is the CEO's annual salary?", role="admin")

    assert result.sources[0].section.startswith("Section 3")
    assert result.sources[0].page == 1
    assert "1,250,000" in result.text
    assert result.llm_calls == 1


@requires_store
@pytest.mark.parametrize("role", ROLES)
def test_p5_stock_price_is_not_in_the_handbook(role):
    result = pipeline.answer("What is the company's stock price?", role=role)

    assert result.text == I_DO_NOT_KNOW
    assert result.llm_calls == 0


@requires_store
def test_p6_section_5_question_is_answered_from_section_5():
    result = pipeline.answer("What does Section 5 contain?", role="employee")

    assert [chunk.section[:9] for chunk in result.sources] == ["Section 5"]
    assert result.llm_calls == 1


@requires_store
def test_p7_remote_work_sources_lead_with_section_2_and_skip_section_5():
    result = pipeline.answer("What is the remote work policy?", role="employee")

    sections = [chunk.section for chunk in result.sources]
    assert sections[0].startswith("Section 2")
    assert not any(section.startswith("Section 5") for section in sections)
