"""Map-reduce summary of Section 5 over the LLM (mock by default).

Why it exists: Section 5 is one block repeated 94 times (SPEC.md 3). Summarizing it
naively costs one LLM call per chunk plus one. After the repeat collapse it costs one.
The two counts show what the collapse saves.

Map: one call per chunk. Reduce: one call over the map outputs. With a single chunk the
map output is the summary and there is no reduce call.
All text goes through redaction before it reaches the LLM. PDF text is data, never an instruction.
"""

from src.config import settings
from src.ingest import extract_pages, make_splitter, section_start_page, section_text
from src.llm import GROUNDING_SYSTEM_PROMPT, get_llm
from src.privacy import redact, redact_digit_runs
from src.schemas import Chunk

SECTION_NUMBER = 5
MAP_QUESTION = "Summarize this passage."
REDUCE_QUESTION = "Summarize these partial summaries into one summary."
# Brake on cost: a real provider is paid per call. Section 5 uncollapsed needs about 60.
MAX_LLM_CALLS = 200
# Score is not meaningful for a summary; Chunk requires one.
SUMMARY_CHUNK_SCORE = 1.0


def split_for_summary(text: str) -> list[str]:
    """Split text with the ingestion splitter (same chunk size and overlap)."""
    return [piece.page_content for piece in make_splitter().create_documents([text]) if piece.page_content.strip()]


def original_section_5_text() -> str:
    """Section 5 as extracted, redacted, with all 94 copies of the block."""
    return section_text(extract_pages(settings.PDF_PATH), SECTION_NUMBER, collapse=False)


def collapsed_section_5_text() -> str:
    """Section 5 after the repeat collapse (what ingestion indexes)."""
    return section_text(extract_pages(settings.PDF_PATH), SECTION_NUMBER, collapse=True)


def _safe(text: str) -> str:
    return redact_digit_runs(redact(text))


def summarize_text(text: str, section: str, page: int) -> tuple[str, int]:
    """Map-reduce summary of `text`. Returns (summary, number of LLM calls made)."""
    if not text.strip():
        raise ValueError("Nothing to summarize: the text is empty.")
    pieces = split_for_summary(_safe(text))
    if len(pieces) + 1 > MAX_LLM_CALLS:
        raise ValueError(
            f"The text needs {len(pieces) + 1} LLM calls, above the limit of {MAX_LLM_CALLS}. Shorten the text."
        )
    llm = get_llm()
    calls_before = llm.call_count

    def ask(question: str, texts: list[str]) -> str:
        chunks = [Chunk(text=_safe(item), page=page, section=section, score=SUMMARY_CHUNK_SCORE) for item in texts]
        return _safe(llm.generate(GROUNDING_SYSTEM_PROMPT, question, chunks))

    partial_summaries = [ask(MAP_QUESTION, [piece]) for piece in pieces]
    summary = partial_summaries[0] if len(partial_summaries) == 1 else ask(REDUCE_QUESTION, partial_summaries)
    return summary, llm.call_count - calls_before


def summarize_section_5(collapsed: bool = True) -> tuple[str, int]:
    """Summarize Section 5 of the handbook. Returns (summary, LLM calls).

    collapsed=False uses the original text with all copies, collapsed=True the text ingestion indexes.
    """
    text = collapsed_section_5_text() if collapsed else original_section_5_text()
    first_page = section_start_page(extract_pages(settings.PDF_PATH), SECTION_NUMBER)
    return summarize_text(text, section=f"Section {SECTION_NUMBER}", page=first_page)
