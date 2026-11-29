"""
The release card and the README results table, from the published results.

``run_release_card`` reads ``summary.json`` and ``run.json`` from
``results/<run name>/`` and renders the card. Given the README, it also
rewrites the results table between two marker lines, so the table is never
edited by hand.
"""

import logging
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ValidationError

from hangar.core.config import PipelineConfig
from hangar.core.errors import field_problems
from hangar.core.records import RunRecord
from hangar.evaluation.release_card import (
    ReleaseCardError,
    release_card,
    results_table,
)
from hangar.evaluation.summary import SeedSummary
from hangar.observability.recorder import RUN_FILE
from hangar.pipelines.seed import SUMMARY_FILE

RESULTS_START = "<!-- results:start -->"
RESULTS_END = "<!-- results:end -->"

logger = logging.getLogger(__name__)


def run_release_card(
    config: PipelineConfig,
    release_date: date,
    version: str,
    *,
    readme: Path | None = None,
    results_dir: Path = Path("results"),
) -> str:
    """
    Render the release card from the published seed results.

    Args:
        config: The pipeline configuration, whose run name gives the
            results folder.
        release_date: The day of the release.
        version: The package version, such as ``0.0.0``.
        readme: The README whose results table to rewrite, or None to
            leave it alone.
        results_dir: The folder of committed results. The files are read
            from ``<results_dir>/<run name>/``.

    Returns:
        The card in Markdown.

    Raises:
        ReleaseCardError: If a results file is missing or invalid, the run
            is not a release run, the summary and the run name different
            seed sets or come from different configurations, or the README
            lacks its markers.
            Nothing is written then.
    """
    folder = results_dir / config.run.name
    summary = _read(folder / SUMMARY_FILE, SeedSummary, "hangar seed summarize")
    run = _read(folder / RUN_FILE, RunRecord, "hangar seed run --release")
    card = release_card(summary, run, version=version, release_date=release_date)

    if readme is not None:
        text = readme.read_text(encoding="utf-8")
        table = results_table(summary, version=version)
        readme.write_text(replace_results(text, table, readme), encoding="utf-8")
        logger.info("rewrote the results table of %s", readme)

    return card


def replace_results(text: str, table: str, source: Path) -> str:
    """
    Put a results table between the marker lines of a README.

    A blank line separates the table from each marker, so the table renders
    the same wherever it sits.

    Args:
        text: The README's text.
        table: The table in Markdown, ending with a newline.
        source: The README's path, for the error message.

    Returns:
        The text with everything between the markers replaced by the table.

    Raises:
        ReleaseCardError: If the text doesn't hold exactly one start marker
            followed by exactly one end marker.
    """
    start = text.find(RESULTS_START)
    end = text.find(RESULTS_END)
    single = text.count(RESULTS_START) == 1 and text.count(RESULTS_END) == 1

    if not single or end < start:
        raise ReleaseCardError(
            f"{source} needs one {RESULTS_START} line followed by one "
            f"{RESULTS_END} line, around the results table"
        )

    before = text[: start + len(RESULTS_START)]

    return f"{before}\n\n{table}\n{text[end:]}"


def _read[Model: BaseModel](path: Path, model: type[Model], writer: str) -> Model:
    if not path.is_file():
        raise ReleaseCardError(f"{path} is missing; run {writer} first")

    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as error:
        problems = [
            f"{path}: {problem.field}: {problem.message}"
            if problem.field
            else f"{path}: {problem.message}"
            for problem in field_problems(error)
        ]

        raise ReleaseCardError("\n".join(problems)) from error
