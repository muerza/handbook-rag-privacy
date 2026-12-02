"""End-to-end answer flow. The order is the security property.

    question -> privacy guard -> blocked? return the refusal and stop
             -> retrieve      -> nothing relevant? "I do not know" and stop
             -> redact -> LLM -> answer + sources

See SPEC.md, section 4, "QUERY".

TODO: implement.
"""
