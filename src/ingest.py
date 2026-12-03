"""Ingestion: PDF -> text -> redaction -> chunks -> embeddings -> local Chroma store.

Contract (SPEC.md, section 4, "INGESTION"):
- Input: the PDF at settings.PDF_PATH.
- Output: a persisted Chroma collection in settings.CHROMA_DIR.
- Privacy steps run BEFORE chunking and embedding (SPEC.md, section 6.2).
- Each chunk keeps metadata: source file, page, section, restricted.
- Idempotent: the collection is rebuilt from scratch, so running it twice
  does not duplicate chunks.

PDF text is data. Nothing here interprets it as an instruction.
"""

import bisect
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import chromadb
from langchain_chroma import Chroma
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

from src.config import settings
from src.embeddings import FastEmbedAdapter
from src.privacy import redact

PAGE_BREAK = "\f"

# SPEC.md 5, "Duplicate handling": a repeated run shorter than this is treated as normal text.
MIN_REPEATED_BLOCK_WORDS = 20

# A "]." or "]" glued to the next "[" ("document].[Audit") would make the last copy of a repeated
# block end with a different word than the first copy, so the collapse would stop one word early and
# leave a stray tail. Splitting the glue gives every copy the same words.
GLUED_BRACKET_PATTERN = re.compile(r"(?<=[.\]])(?=\[)")

# "SECTION 3: COMPENSATION & BENEFITS (RESTRICTED ACCESS)". The title is the run of
# uppercase words after the colon. It can cross a page break, which is why this runs
# on the joined text and not page by page (SPEC.md 3, "Two extraction details").
SECTION_HEADER_PATTERN = re.compile(r"SECTION (\d+):\s*((?:[A-Z&(),\-]+\s+)+)")

# Chroma stores cosine distance when this is set at creation (SPEC.md 5, "Decision: create the collection with cosine").
COLLECTION_METADATA = {"hnsw:space": "cosine"}

# Chroma's embedding batch limit is far above this; it only keeps memory use small.
EMBED_BATCH_SIZE = 64


@dataclass(frozen=True)
class ChunkRecord:
    """One chunk ready to be stored."""

    text: str
    page: int
    section: str
    restricted: bool


@dataclass(frozen=True)
class _Section:
    label: str
    restricted: bool
    start: int
    end: int


def extract_pages(pdf_path: Path) -> list[str]:
    """Read the text of each page of the PDF."""
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF not found at {pdf_path}. Check PDF_PATH or add the file.")
    return [page.extract_text() or "" for page in PdfReader(str(pdf_path)).pages]


def redact_joined_pages(pages: list[str]) -> list[str]:
    """Redact the joined text, then split it back into pages.

    Redaction runs on the joined text so a value split by a page break is still caught.
    """
    redacted = redact(PAGE_BREAK.join(pages))
    redacted_pages = redacted.split(PAGE_BREAK)
    if len(redacted_pages) != len(pages):
        raise ValueError(
            "Redaction removed a page break, so page numbers can no longer be tracked. "
            "Check redact() for patterns that match form-feed characters."
        )
    return redacted_pages


def tokenize_with_pages(pages: list[str]) -> tuple[list[str], list[int]]:
    """Split pages into words. Returns the words and the 1-based page of each word."""
    words: list[str] = []
    word_pages: list[int] = []
    for page_number, page_text in enumerate(pages, start=1):
        page_words = GLUED_BRACKET_PATTERN.sub(" ", page_text).split()
        words.extend(page_words)
        word_pages.extend([page_number] * len(page_words))
    return words, word_pages


def collapse_repeated_blocks(words: list[str], word_pages: list[int]) -> tuple[list[str], list[int]]:
    """Remove runs of words that already appeared earlier. Keeps the first copy.

    LZ-style: when the next MIN_REPEATED_BLOCK_WORDS words were seen before, skip
    the whole matching run. Done on words (not on chunks) because copies of a block
    split at different offsets in 800-character windows (SPEC.md 5).
    Runs in one pass over the words, so it always ends.
    """
    block = MIN_REPEATED_BLOCK_WORDS
    kept_words: list[str] = []
    kept_pages: list[int] = []
    first_position_of: dict[tuple[str, ...], int] = {}
    index = 0
    while index < len(words):
        window = tuple(words[index : index + block])
        earlier_start = first_position_of.get(window) if len(window) == block else None
        if earlier_start is None:
            kept_words.append(words[index])
            kept_pages.append(word_pages[index])
            if len(kept_words) >= block:
                first_position_of.setdefault(tuple(kept_words[-block:]), len(kept_words) - block)
            index += 1
            continue
        match_length = 0
        while (
            index + match_length < len(words)
            and earlier_start + match_length < len(kept_words)
            and words[index + match_length] == kept_words[earlier_start + match_length]
        ):
            match_length += 1
        index += match_length
    return kept_words, kept_pages


def _find_sections(text: str) -> list[_Section]:
    """Split the joined text into sections by their headers.

    Text before the first header (the handbook title) joins the first section, so it is
    not a 64-character chunk of its own. Text with no header at all is one unrestricted section.
    """
    headers = list(SECTION_HEADER_PATTERN.finditer(text))
    if not headers:
        return [_Section("Document", False, 0, len(text))]
    sections = []
    for position, header in enumerate(headers):
        number, title = header.group(1), header.group(2).strip()
        start = 0 if position == 0 else header.start()
        end = headers[position + 1].start() if position + 1 < len(headers) else len(text)
        restricted = number in settings.RESTRICTED_SECTION_NUMBERS or "RESTRICTED" in title.upper()
        sections.append(_Section(f"Section {number}: {title}", restricted, start, end))
    return sections


def make_splitter() -> RecursiveCharacterTextSplitter:
    """The one splitter used for chunks and for the summary (same size and overlap)."""
    return RecursiveCharacterTextSplitter(
        chunk_size=settings.CHUNK_SIZE,
        chunk_overlap=settings.CHUNK_OVERLAP,
        add_start_index=True,
    )


def section_text(pages: list[str], number: int, collapse: bool) -> str:
    """Redacted text of one section, with or without the repeat collapse. For the summary demo."""
    words, word_pages = tokenize_with_pages(redact_joined_pages(pages))
    if collapse:
        words, word_pages = collapse_repeated_blocks(words, word_pages)
    text = " ".join(words)
    prefix = f"Section {number}:"
    for section in _find_sections(text):
        if section.label.startswith(prefix):
            return text[section.start : section.end]
    raise ValueError(f"Section {number} not found in the text. Check the PDF.")


def section_start_page(pages: list[str], number: int) -> int:
    """1-based page where "SECTION <number>:" starts. Matches on words: raw page text has newlines between them."""
    words, word_pages = tokenize_with_pages(redact_joined_pages(pages))
    for index in range(len(words) - 1):
        if words[index] == "SECTION" and words[index + 1] == f"{number}:":
            return word_pages[index]
    raise ValueError(f"Section {number} not found in the text. Check the PDF.")


def _normalized_hash(text: str) -> str:
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def build_chunks(pages: list[str]) -> list[ChunkRecord]:
    """Pages -> redact -> collapse repeats -> split by section -> drop duplicate chunks."""
    redacted_pages = redact_joined_pages(pages)
    words, word_pages = tokenize_with_pages(redacted_pages)
    words, word_pages = collapse_repeated_blocks(words, word_pages)

    text = " ".join(words)
    word_starts: list[int] = []
    offset = 0
    for word in words:
        word_starts.append(offset)
        offset += len(word) + 1

    splitter = make_splitter()
    seen_hashes: set[str] = set()
    records: list[ChunkRecord] = []
    for section in _find_sections(text):
        section_text = text[section.start : section.end]
        for document in splitter.create_documents([section_text]):
            chunk_text = document.page_content
            chunk_hash = _normalized_hash(chunk_text)
            if not chunk_text.strip() or chunk_hash in seen_hashes:
                continue
            seen_hashes.add(chunk_hash)
            absolute_start = section.start + document.metadata["start_index"]
            word_index = max(bisect.bisect_right(word_starts, absolute_start) - 1, 0)
            records.append(ChunkRecord(chunk_text, word_pages[word_index], section.label, section.restricted))
    return records


def open_vectorstore(embeddings, chroma_dir: Path, collection_name: str, create: bool) -> Chroma:
    """Open the Chroma collection (cosine distance, set when the collection is created)."""
    return Chroma(
        collection_name=collection_name,
        embedding_function=embeddings,
        persist_directory=str(chroma_dir),
        collection_metadata=COLLECTION_METADATA,
        create_collection_if_not_exists=create,
    )


def _drop_collection_if_exists(chroma_dir: Path, collection_name: str) -> None:
    client = chromadb.PersistentClient(path=str(chroma_dir))
    existing_names = {getattr(collection, "name", collection) for collection in client.list_collections()}
    if collection_name in existing_names:
        client.delete_collection(collection_name)


def ingest(
    pdf_path: Path | None = None,
    chroma_dir: Path | None = None,
    collection_name: str | None = None,
    pages: list[str] | None = None,
) -> int:
    """Build the store from the PDF (or from `pages`, for tests). Returns the chunk count."""
    pdf_path = pdf_path or settings.PDF_PATH
    chroma_dir = chroma_dir or settings.CHROMA_DIR
    collection_name = collection_name or settings.COLLECTION_NAME

    records = build_chunks(pages if pages is not None else extract_pages(pdf_path))
    if not records:
        raise ValueError(f"No text found in {pdf_path}. Nothing to ingest.")

    # Rebuild from scratch: the PDF is the single source, so this keeps ingestion idempotent.
    _drop_collection_if_exists(chroma_dir, collection_name)
    store = open_vectorstore(FastEmbedAdapter(local_files_only=False), chroma_dir, collection_name, create=True)
    source_name = pdf_path.name
    for batch_start in range(0, len(records), EMBED_BATCH_SIZE):
        batch = records[batch_start : batch_start + EMBED_BATCH_SIZE]
        store.add_texts(
            texts=[record.text for record in batch],
            metadatas=[
                {
                    "source": source_name,
                    "page": record.page,
                    "section": record.section,
                    "restricted": record.restricted,
                }
                for record in batch
            ],
            ids=[f"chunk-{batch_start + offset:05d}" for offset in range(len(batch))],
        )
    return len(records)


if __name__ == "__main__":
    print(f"Ingested {ingest()} chunks into {settings.CHROMA_DIR}")
