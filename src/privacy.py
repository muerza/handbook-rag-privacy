"""Privacy layer. Runs locally: no network, no LLM.

Two responsibilities (SPEC.md, section 6):
1. Guard: decide whether a question asks for Social Security Numbers.
   A pure function of the question text.
2. Redaction: mask sensitive number patterns in text.
   Used at ingestion and again on retrieved text.

Never log or return the matched value.

TODO: implement. Tests first (tests/test_privacy.py).
"""
