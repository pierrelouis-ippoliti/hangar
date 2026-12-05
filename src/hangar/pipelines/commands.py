"""
What each ``hangar`` subcommand runs, with its logging and its errors.

``cli`` turns the command line into a command name and a configuration path;
everything after that happens here, so ``cli`` imports nothing but this
package.
"""

import logging
import os
import sys
import time
from datetime import UTC, date, datetime
from importlib.metadata import version
from pathlib import Path

from hangar.core.config import PipelineConfig, config_hash
from hangar.core.errors import ConfigError, HangarError
from hangar.observability.logs import (
    close_logging,
    configure_logging,
    log_context,
    new_run_id,
)
from hangar.pipelines.ask import run_ask
from hangar.pipelines.chunk import run_chunk
from hangar.pipelines.config import load_pipeline_config
from hangar.pipelines.doctor import run_checks
from hangar.pipelines.embed import run_embed
from hangar.pipelines.fetch import run_fetch
from hangar.pipelines.index import run_index
from hangar.pipelines.parse import run_parse
from hangar.pipelines.passage import (
    format_locations,
    format_passage,
    load_parsed_document,
)
from hangar.pipelines.release import run_release_card
from hangar.pipelines.search import format_results, run_search
from hangar.pipelines.seed import review_seed, run_seed, summarize_seed
from hangar.pipelines.settings import Settings, load_settings

logger = logging.getLogger(__name__)


def run_command(
    command: str,
    config_path: Path,
    question: str | None = None,
    *,
    record: bool = False,
    release: bool = False,
    document: str | None = None,
    location: str | None = None,
    release_date: date | None = None,
    readme: Path | None = None,
    question_id: str | None = None,
    every_question: bool = False,
) -> int:
    """
    Run one ``hangar`` subcommand as a logged run.

    Reads the settings and the pipeline file, starts a run with its own ID
    and log file (``<data folder>/logs/<run ID>.jsonl``), then runs the
    command, logging its duration when it succeeds. The run ID holds the
    config hash, so an unusable settings or pipeline file is reported on
    the screen before the run starts. Errors after that are logged rather
    than raised, so they go through the same redaction as every other
    record.

    Args:
        command: The subcommand, such as ``doctor`` or ``seed run``.
        config_path: The pipeline file to read.
        question: The question, for the commands that take one, such as
            ``search``.
        record: For ``ask``, whether to write the answer record too.
        release: For ``seed run``, whether it is a release run, which
            refuses a checkout with changes.
        document: For ``passage``, the document ID.
        location: For ``passage``, the location of the page or section to
            print, or None to list the document's locations.
        release_date: For ``release-card``, the day of the release.
        readme: For ``release-card``, the README whose results table to
            rewrite, or None to leave it alone.
        question_id: For ``seed review``, the question to review.
        every_question: For ``seed review``, whether to review every
            question instead of one.

    Returns:
        The exit code: 0 on success, 1 on failure.
    """
    try:
        settings = load_settings()
        config = load_pipeline_config(config_path)
    except ConfigError as error:
        # Logging needs the settings and the run ID, so these errors go
        # straight to the screen.
        print(f"hangar: {error}", file=sys.stderr)
        return 1

    config_digest = config_hash(config)
    run_id = new_run_id(config_digest, datetime.now(UTC))
    log_file = settings.data_dir / "logs" / f"{run_id}.jsonl"
    key = settings.mistral_api_key

    configure_logging(
        settings.log_level,
        log_file,
        secrets=[key.get_secret_value()] if key else [],
    )

    with log_context(run_id=run_id, stage=command):
        try:
            logger.info("run ID %s, logging to %s", run_id, log_file)
            logger.info("read %s, config hash %s", config_path, config_digest)
            started = time.monotonic()
            exit_code = _run(
                command,
                settings,
                config,
                question,
                run_id,
                record,
                release,
                document,
                location,
                release_date,
                readme,
                question_id,
                every_question,
            )

            if exit_code == 0:
                logger.info(
                    "hangar %s finished in %.1f s", command, time.monotonic() - started
                )

            return exit_code
        except HangarError as error:
            logger.error("%s", error)
            return 1
        except Exception:
            logger.exception("hangar %s stopped on an unexpected error", command)
            return 1
        finally:
            close_logging()


def _run(
    command: str,
    settings: Settings,
    config: PipelineConfig,
    question: str | None,
    run_id: str,
    record: bool,
    release: bool,
    document: str | None,
    location: str | None,
    release_date: date | None,
    readme: Path | None,
    question_id: str | None,
    every_question: bool,
) -> int:
    if command == "doctor":
        return _doctor(settings, config)

    if command == "fetch":
        run_fetch(settings, config)

        return 0

    if command == "parse":
        run_parse(settings, config)

        return 0

    if command == "chunk":
        run_chunk(settings, config)

        return 0

    if command == "embed":
        run_embed(settings, config)

        return 0

    if command == "index":
        run_index(settings, config)

        return 0

    if command == "search":
        return _search(settings, config, question)

    if command == "ask":
        return _ask(settings, config, question, run_id, record)

    if command == "seed run":
        run_seed(settings, config, run_id, release=release)

        return 0

    if command == "seed summarize":
        summarize_seed(config)

        return 0

    if command == "seed review" and (question_id is not None or every_question):
        # Like search results, the review goes to standard output, so it can
        # be piped into less. It holds chunk text, so it is never saved.
        _print_to_pipe(review_seed(settings, config, question_id))

        return 0

    if command == "passage" and document is not None:
        print(_passage(settings, config, document, location))

        return 0

    if command == "release-card" and release_date is not None:
        # Like search results, the card goes to standard output. It ends
        # with its own newline, so a redirected file holds the card exactly.
        card = run_release_card(config, release_date, version("hangar"), readme=readme)
        print(card, end="")

        return 0

    # argparse checks the command line first, so only a direct call with an
    # unknown command or a missing argument ends here.
    logger.error(
        "hangar %s: the command or its arguments are invalid; see hangar --help",
        command,
    )

    return 1


def _doctor(settings: Settings, config: PipelineConfig) -> int:
    results = run_checks(settings, config)

    for result in results:
        if result.passed:
            logger.info("pass  %s: %s", result.name, result.detail)
        else:
            logger.error("fail  %s: %s", result.name, result.detail)

    failed = [result.name for result in results if not result.passed]

    if failed:
        logger.error(
            "%d of %d checks failed: %s", len(failed), len(results), ", ".join(failed)
        )
        return 1

    logger.info("all %d checks passed", len(results))

    return 0


def _search(settings: Settings, config: PipelineConfig, question: str | None) -> int:
    question = _given_question("search", question)

    if question is None:
        return 1

    results = run_search(settings, config, question)
    # The results go to standard output, apart from the log lines on
    # standard error, so they can be piped or saved.
    print(format_results(results))

    return 0


def _ask(
    settings: Settings,
    config: PipelineConfig,
    question: str | None,
    run_id: str,
    record: bool,
) -> int:
    question = _given_question("ask", question)

    if question is None:
        return 1

    # Like search results, the answer goes to standard output.
    print(run_ask(settings, config, question, run_id, record=record))

    return 0


def _passage(
    settings: Settings, config: PipelineConfig, document_id: str, location: str | None
) -> str:
    document = load_parsed_document(settings, config, document_id)

    # Like search results, the text goes to standard output, so it can be
    # piped or saved.
    if location is None:
        return format_locations(document)

    return format_passage(document, location)


def _print_to_pipe(text: str) -> None:
    """
    Print text that may be piped into a reader that stops early, such as head.
    """
    try:
        print(text)
        sys.stdout.flush()
    except BrokenPipeError:
        # The reader has all it wants. Python flushes standard output again
        # on exit, so it is pointed at /dev/null, where that flush can't fail.
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())


def _given_question(command: str, question: str | None) -> str | None:
    if question is not None and question.strip():
        return question

    logger.error(
        "hangar %s needs a question, such as: "
        "hangar %s 'What is a maintenance release?'",
        command,
        command,
    )

    return None
