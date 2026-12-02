"""Command line entry point (SPEC.md, section 7).

    python -m src.cli ingest
    python -m src.cli ask "What is the remote work policy?"
    python -m src.cli ask "What is the CEO's annual salary?" --role admin

`ask` prints the answer, the source pages, and one line with the guard
decision and the LLM call count (SPEC.md 6.4).
Decision log lines go to stderr (SPEC.md 6.2 rule 5).
"""

import argparse
import logging
import sys

from src import pipeline
from src.config import settings
from src.privacy import redact, redact_digit_runs
from src.schemas import Answer

EXIT_OK = 0
EXIT_ERROR = 1
LOG_FORMAT = "%(levelname)s %(name)s %(message)s"


def _redact_for_stderr(message: str) -> str:
    """Error messages can quote user input, so they get the same output redaction as answers."""
    return redact_digit_runs(redact(message))


class _RedactingArgumentParser(argparse.ArgumentParser):
    """argparse quotes bad arguments in its errors ("unrecognized arguments: ..."). Redact them first."""

    def error(self, message: str):
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {_redact_for_stderr(message)}\n")


def _configure_logging() -> None:
    # Our decision lines at INFO; third-party libraries only at WARNING, so stderr stays readable.
    logging.basicConfig(level=logging.WARNING, format=LOG_FORMAT, stream=sys.stderr)
    logging.getLogger("src").setLevel(logging.INFO)


def _build_parser() -> argparse.ArgumentParser:
    parser = _RedactingArgumentParser(
        prog="python -m src.cli", description="Handbook RAG with a local privacy layer."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ingest", help="Rebuild the vector store from the handbook PDF.")
    ask = commands.add_parser("ask", help="Ask a question about the handbook.")
    ask.add_argument("question")
    ask.add_argument(
        "--role",
        choices=(settings.DEFAULT_ROLE, settings.ADMIN_ROLE),
        default=settings.DEFAULT_ROLE,
        help="Demonstrates the retrieval filter. It is not authentication (SPEC.md 8).",
    )
    return parser


def format_answer(result: Answer) -> str:
    """Answer text, then the source pages, then the guard line."""
    lines = [result.text, ""]
    if result.sources:
        lines.append("Sources:")
        lines += [f"  - page {chunk.page}, {chunk.section} (score {chunk.score:.3f})" for chunk in result.sources]
    else:
        lines.append("Sources: none")
    decision = "BLOCK" if result.guard.blocked else "ALLOW"
    lines.append(f"guard: decision={decision} rule={result.guard.rule or '-'} llm_calls={result.llm_calls}")
    return "\n".join(lines)


def _run_ingest() -> int:
    # Imported here so `ask` does not pay for the PDF reader and splitter imports.
    from src.ingest import ingest

    chunk_count = ingest()
    print(f"Ingested {chunk_count} chunks into {settings.CHROMA_DIR}")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    """Parse the arguments, run the command, and return the exit code."""
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "ingest":
            return _run_ingest()
        print(format_answer(pipeline.answer(args.question, role=args.role)))
        return EXIT_OK
    except (FileNotFoundError, ValueError) as error:
        print(f"Error: {_redact_for_stderr(str(error))}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    # Logging is set up only when run as a program, so importing main() in tests changes no global state.
    _configure_logging()
    sys.exit(main())
