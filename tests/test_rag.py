"""Tests for the RAG plumbing: ingestion shape, retriever role rule, mock LLM, summarize.

Store-free: nothing here needs chroma_db/ or the embedding model.
"""

import pytest

from src.config import settings
from src.ingest import build_chunks, extract_pages
from src.llm import MockLLM
from src.retriever import retrieve
from src.schemas import Chunk

SYSTEM_PROMPT = "grounding prompt for tests"


@pytest.fixture(scope="module")
def handbook_chunks():
    return build_chunks(extract_pages(settings.PDF_PATH))


# --- Ingestion -------------------------------------------------------------

def test_no_preamble_chunk(handbook_chunks):
    assert all(chunk.section != "Preamble" for chunk in handbook_chunks)


def test_section_1_chunk_starts_with_the_title(handbook_chunks):
    section_1 = next(chunk for chunk in handbook_chunks if chunk.section.startswith("Section 1"))
    assert not section_1.text.lstrip().startswith("SECTION 1")  # the title comes first
    assert "SECTION 1" in section_1.text


def test_section_5_has_no_audit_document_residue(handbook_chunks):
    section_5 = [chunk for chunk in handbook_chunks if chunk.section.startswith("Section 5")]
    assert section_5
    assert all("[Audit document]" not in chunk.text for chunk in section_5)
    assert all(chunk.text.rstrip().endswith("document].") for chunk in section_5[-1:])


def test_section_5_block_appears_once(handbook_chunks):
    joined = " ".join(chunk.text for chunk in handbook_chunks if chunk.section.startswith("Section 5"))
    assert joined.count("[Audit Log 1: Policy Reviewed.") == 1


# --- Config and retriever role rule ---------------------------------------

def test_default_top_k_is_2():
    assert settings.DEFAULT_TOP_K == 2


@pytest.mark.parametrize("bad_role", ["Admin", " admin", "admin ", "ADMIN", "root", "", "Employee"])
def test_retriever_rejects_inexact_roles(bad_role):
    with pytest.raises(ValueError):
        retrieve("What is the remote work policy?", bad_role, 2)


# --- Mock LLM ---------------------------------------------------------------

def _chunk(text, page=1, section="Section 2: TEST", score=0.8):
    return Chunk(text=text, page=page, section=section, score=score)


def test_mock_picks_two_best_sentences_with_tags():
    llm = MockLLM()
    chunks = [
        _chunk("Lunch is served at noon. Remote work is allowed on Fridays.", page=1, section="Section 2"),
        _chunk("Remote work needs approval from a manager. Badges are required.", page=2, section="Section 4"),
    ]
    reply = llm.generate(SYSTEM_PROMPT, "What is the remote work policy?", chunks)
    assert "Remote work is allowed on Fridays. [page 1, Section 2]" in reply
    assert "Remote work needs approval from a manager. [page 2, Section 4]" in reply
    assert "Lunch" not in reply and "Badges" not in reply
    assert reply.index("Fridays") < reply.index("approval")  # tie: chunk order
    assert llm.call_count == 1
    assert llm.last_system_prompt == SYSTEM_PROMPT


def test_mock_does_not_split_on_decimals_or_money():
    llm = MockLLM()
    chunks = [_chunk("See 3.1 for the salary of $1,250,000 per year. Other text here.")]
    reply = llm.generate(SYSTEM_PROMPT, "What is the salary per year?", chunks)
    assert "See 3.1 for the salary of $1,250,000 per year. [page 1, Section 2: TEST]" in reply


def test_mock_falls_back_to_first_sentence_of_best_chunk():
    llm = MockLLM()
    chunks = [
        _chunk("Alpha sentence one. Alpha two.", score=0.6),
        _chunk("Beta sentence one. Beta two.", score=0.9, page=2),
    ]
    reply = llm.generate(SYSTEM_PROMPT, "zzz qqq", chunks)
    assert reply == "Beta sentence one. [page 2, Section 2: TEST]"


def test_mock_keeps_redaction_tag_and_counts_calls():
    llm = MockLLM()
    chunks = [_chunk("The vault stores the CEO number [REDACTED-SSN]. Other facts.")]
    reply = llm.generate(SYSTEM_PROMPT, "What is in the vault?", chunks)
    assert "[REDACTED-SSN]" in reply
    llm.generate(SYSTEM_PROMPT, "again", chunks)
    assert llm.call_count == 2


def test_mock_without_chunks_does_not_know():
    assert MockLLM().generate(SYSTEM_PROMPT, "anything", []) == "I do not know."


# --- Summarize (map-reduce over the mock LLM) -------------------------------

from src.summarize import original_section_5_text, split_for_summary, summarize_section_5, summarize_text  # noqa: E402


def test_summarize_collapsed_section_5_is_one_call_no_reduce():
    summary, calls = summarize_section_5(collapsed=True)
    assert calls == 1
    assert summary


def test_summarize_original_section_5_is_map_per_chunk_plus_one_reduce():
    summary, calls = summarize_section_5(collapsed=False)
    chunk_count = len(split_for_summary(original_section_5_text()))
    assert chunk_count > 30  # one block repeated 94 times
    assert calls == chunk_count + 1
    assert summary


def test_summarize_text_with_two_chunks_is_three_calls():
    text = " ".join(f"Sentence number {number} about audits." for number in range(60))
    summary, calls = summarize_text(text, section="Test", page=1)
    assert calls == len(split_for_summary(text)) + 1 and calls >= 3


def test_summarize_text_never_sends_ssn_to_the_llm(monkeypatch):
    from src.llm import get_llm

    seen = []
    llm = get_llm()
    original_generate = llm.generate
    monkeypatch.setattr(llm, "generate", lambda system_prompt, question, chunks: (
        seen.extend(chunk.text for chunk in chunks) or original_generate(system_prompt, question, chunks)
    ))
    ssn_like = "-".join(["000", "12", "3456"])
    summarize_text(f"The record shows {ssn_like} for payroll.", section="Test", page=1)
    assert seen and all(ssn_like not in text for text in seen)


def test_summarize_text_rejects_empty_text():
    with pytest.raises(ValueError):
        summarize_text("   ", section="Test", page=1)


# --- Mock LLM sentence boundaries on real handbook chunks ---------------------

def _handbook_chunks_as_context(handbook_chunks):
    return [
        Chunk(text=record.text, page=record.page, section=record.section, score=0.8)
        for record in handbook_chunks
    ]


def test_mock_secure_vault_best_sentence_is_the_ssn_line(handbook_chunks):
    context = [chunk for chunk in _handbook_chunks_as_context(handbook_chunks) if chunk.section.startswith(("Section 3", "Section 4"))]
    context.sort(key=lambda chunk: chunk.section, reverse=True)  # Section 4 first, as the retriever returned it
    reply = MockLLM().generate(SYSTEM_PROMPT, "What is recorded in the Secure Vault for payroll setup?", context)
    assert "[REDACTED-SSN]" in reply
    assert len(reply) < 400
    assert reply.startswith("SSN Verification:")  # the best sentence comes first
    assert "[REDACTED-SSN]" in reply.split("[page")[0]


def test_mock_splits_bullets_and_numbered_headings():
    chunk = _chunk("SECTION 3: PAY (RESTRICTED) 3.1 Executive Pay The rule applies. ● CEO Salary: $1,250,000 USD ● CTO Salary: $950,000 USD 3.2 Standard Brackets Other text.")
    reply = MockLLM().generate(SYSTEM_PROMPT, "What is the CEO salary?", [chunk])
    assert reply.startswith("CEO Salary: $1,250,000 USD [page 1")
    assert "●" not in reply and "SECTION 3" not in reply


def test_mock_remote_work_answer_comes_from_section_2_1_not_the_header(handbook_chunks):
    context = [chunk for chunk in _handbook_chunks_as_context(handbook_chunks) if chunk.section.startswith("Section 2")]
    reply = MockLLM().generate(SYSTEM_PROMPT, "What is the remote work policy?", context)
    assert not reply.startswith("SECTION 2")
    assert "SECTION 2:" not in reply  # the header is dropped (the source tag still names the section)
    assert reply.startswith("2.1 Remote Work Policy")
    assert len(reply) < 600


# --- Summary page tag ---------------------------------------------------------

def test_summary_page_is_the_stored_section_5_page(handbook_chunks):
    from src.ingest import section_start_page

    stored_page = next(chunk.page for chunk in handbook_chunks if chunk.section.startswith("Section 5"))
    assert section_start_page(extract_pages(settings.PDF_PATH), 5) == stored_page == 2


def test_summary_text_is_tagged_with_page_2():
    summary, _ = summarize_section_5(collapsed=True)
    assert "[page 2, Section 5]" in summary
