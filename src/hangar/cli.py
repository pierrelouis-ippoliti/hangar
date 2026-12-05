"""The `hangar` command line."""

import argparse
from collections.abc import Sequence
from datetime import date
from importlib.metadata import version
from pathlib import Path

from hangar.pipelines.commands import run_command

DEFAULT_CONFIG = Path("configs/pipelines/v0.yaml")

COMMANDS = {
    "doctor": "check that this machine is ready to run Hangar",
    "fetch": "download the corpus documents and check their hashes",
    "parse": "turn each document into one canonical text",
    "chunk": "split the canonical texts into chunks",
    "embed": "turn the chunks into vectors",
    "index": "load the vectors into Qdrant",
    "search": "find the passages for a question, without the language model",
    "ask": "answer a question from the documents, with citations",
    "passage": "print the parsed text of a page or section, to copy quotes",
    "release-card": "print the release card from the published seed results",
}

# The commands that take a question as their first argument.
QUESTION_COMMANDS = {"search", "ask"}

SEED_COMMANDS = {
    "run": "answer every seed question",
    "summarize": "summarize the scores of a seed run",
    "review": "print a seed answer with its evidence and chunks, to score it",
}


def build_parser() -> argparse.ArgumentParser:
    """
    Build the argument parser for the `hangar` command.

    Returns:
        A parser with `--version` and one subcommand per pipeline stage.
        Every subcommand takes `--config`; `search` and `ask` also take a
        question, and `ask` takes `--record`. `passage` takes a document ID
        and an optional location. `seed run` takes `--release`.
        `seed review` takes a question ID or `--all`. `release-card` takes
        `--date` and `--readme`.
    """
    parser = argparse.ArgumentParser(
        prog="hangar",
        description="Hangar - cited answers from aircraft maintenance documents.",
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"hangar {version('hangar')}",
    )

    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    for name, summary in COMMANDS.items():
        command = _add_command(commands, name, summary)

        if name in QUESTION_COMMANDS:
            command.add_argument("question", help="the question, in quotes")

        if name == "ask":
            command.add_argument(
                "--record",
                action="store_true",
                help="also write the answer record to <data folder>/runs/<run ID>/",
            )

        if name == "passage":
            _add_passage_arguments(command)

        if name == "release-card":
            _add_release_card_arguments(command)

    seed = commands.add_parser("seed", help="run or summarize the seed questions")

    seed_commands = seed.add_subparsers(
        dest="seed_command", required=True, metavar="command"
    )

    for name, summary in SEED_COMMANDS.items():
        command = _add_command(seed_commands, name, summary)

        if name == "run":
            command.add_argument(
                "--release",
                action="store_true",
                help=(
                    "publish the results to results/<run name>/; refuses to "
                    "run unless the checkout is a clean commit"
                ),
            )

        if name == "review":
            _add_review_arguments(command)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """
    Run the `hangar` command.

    Args:
        argv: The command-line arguments, without the program name.
            Defaults to the arguments the process was started with.

    Returns:
        The exit code: 0 on success, 1 when the command fails.
    """
    args = build_parser().parse_args(argv)

    command = args.command

    if command == "seed":
        command = f"seed {args.seed_command}"

    return run_command(
        command,
        args.config,
        getattr(args, "question", None),
        record=getattr(args, "record", False),
        release=getattr(args, "release", False),
        document=getattr(args, "document", None),
        location=getattr(args, "location", None),
        release_date=getattr(args, "date", None),
        readme=getattr(args, "readme", None),
        question_id=getattr(args, "question_id", None),
        every_question=getattr(args, "every_question", False),
    )


def _add_command(
    commands: "argparse._SubParsersAction[argparse.ArgumentParser]",
    name: str,
    summary: str,
) -> argparse.ArgumentParser:
    command = commands.add_parser(name, help=summary, description=summary)

    command.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help="the pipeline file (default: %(default)s)",
    )

    return command


def _add_passage_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("document", help="the document ID, such as tc-std-571")
    command.add_argument(
        "location",
        nargs="?",
        help="p142 (a PDF page index), s571.10 (a section) or front; "
        "without it, the document's locations are listed",
    )


def _add_review_arguments(command: argparse.ArgumentParser) -> None:
    chosen = command.add_mutually_exclusive_group(required=True)
    chosen.add_argument("question_id", nargs="?", help="the question, such as q-0001")
    chosen.add_argument(
        "--all",
        dest="every_question",
        action="store_true",
        help="every question in file order, to pipe into less",
    )


def _add_release_card_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--date",
        type=date.fromisoformat,
        required=True,
        help="the day of the release, such as 2026-12-10",
    )
    command.add_argument(
        "--readme",
        type=Path,
        help="also rewrite the results table between the markers of this README",
    )
