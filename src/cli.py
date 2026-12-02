"""Command line entry point (SPEC.md, section 7).

    python -m src.cli ingest
    python -m src.cli ask "What is the remote work policy?"
    python -m src.cli ask "What is the CEO's annual salary?" --role admin

`ask` prints the answer, the source pages, and one line with the guard
decision and the LLM call count (SPEC.md 6.4).
"""

import argparse
import sys

from src import pipeline
from src.config import settings
from src.schemas import Answer

EXIT_OK = 0
EXIT_ERROR = 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.cli", description="Handbook RAG with a local privacy layer.")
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
        print(f"Error: {error}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
