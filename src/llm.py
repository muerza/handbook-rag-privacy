"""LLM access behind one small interface.

- Mock (default): deterministic, no network. It counts its calls, so tests
  can prove that a blocked question never reached it.
- Real provider (optional): used only when LLM_PROVIDER is set and a key
  is present. It only ever receives redacted context.

TODO: implement.
"""
