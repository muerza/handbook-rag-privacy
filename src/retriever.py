"""Retrieval: question -> top-k relevant chunks from the local Chroma store.

Contract (SPEC.md, section 4, step 2):
- Returns chunks with text, page, section and score.
- Returns an empty list when nothing is relevant enough.
- Never called for a blocked question. The privacy guard runs first.

TODO: implement.
"""
