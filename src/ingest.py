"""Ingestion: PDF -> text -> redaction -> chunks -> embeddings -> local Chroma store.

Contract (SPEC.md, section 4, "INGESTION"):
- Input: the PDF at settings.PDF_PATH.
- Output: a persisted Chroma collection in settings.CHROMA_DIR.
- Privacy steps run BEFORE chunking and embedding (SPEC.md, section 6.2).
- Each chunk keeps metadata: source file, page, section.
- Idempotent: running it twice does not duplicate chunks.

TODO: implement.
"""
