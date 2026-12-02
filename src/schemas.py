"""Types shared between modules (SPEC.md, section 5.1). Frozen contract.

Owner: orchestrator. Agents import these types and never define their own copy.
A change here is a change to the contract: report it, do not edit it.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class GuardResult:
    """Decision of the privacy guard for one question.

    `rule` names the rule that blocked the question, never the matched text,
    so it is safe to log (SPEC.md, 6.2, rule 5).
    """

    blocked: bool
    rule: str | None


@dataclass(frozen=True)
class Chunk:
    """One retrieved piece of the handbook.

    `score` is the relevance score from the search with scores, before MMR,
    so the "I do not know" threshold can be checked against it.
    """

    text: str
    page: int
    section: str
    score: float


@dataclass(frozen=True)
class Answer:
    """What the pipeline returns for one question.

    `llm_calls` is part of the contract so tests and the CLI can show
    that a blocked question never reached the LLM (SPEC.md, 6.4).
    """

    text: str
    sources: list[Chunk]
    guard: GuardResult
    llm_calls: int
