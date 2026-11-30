"""
The release card: the facts of a release and its seed set results, in Markdown.

It is rendered from the release's results files, ``summary.json`` and
``run.json``, so no figure is typed by hand (#36). The README results table
reuses the card's score rows. Both hold counts, IDs and hashes only, never
question or document text (ADR-0003), and the same files always give the
same Markdown.
"""

from datetime import date

from hangar.core.errors import HangarError
from hangar.core.provenance import CodeVersion, Hardware
from hangar.core.records import RunRecord
from hangar.evaluation.summary import CitationGap, ScoreCounts, SeedSummary

# Hashes and commits are cut to this many characters, enough to find them.
SHORT_HASH = 12


class ReleaseCardError(HangarError):
    """Results files that can't make a release card."""


def git_tag(version: str) -> str:
    """
    The git tag of a version: ``v`` followed by the version, such as ``v0.0.0``.
    """
    return f"v{version}"


def release_card(
    summary: SeedSummary, run: RunRecord, *, version: str, release_date: date
) -> str:
    """
    Render the release card.

    Args:
        summary: The seed summary, read from ``summary.json``.
        run: The seed run's record, read from ``run.json``.
        version: The package version, such as ``0.0.0``. The git tag is
            ``v`` followed by it.
        release_date: The day of the release.

    Returns:
        The card in Markdown: a table of the release's facts, then the seed
        set results.

    Raises:
        ReleaseCardError: If the run is not a release run, or the summary
            and the run name different seed sets or come from different
            configurations.
    """
    code = _release_code(summary, run)
    lines = [
        "## Release card",
        "",
        "| Field | Value |",
        "| --- | --- |",
        *_fact_rows(summary, run, code, version, release_date),
        "",
        "### Seed set results",
        "",
        *_score_rows(summary.scores),
    ]

    return "\n".join(lines) + "\n"


def results_table(summary: SeedSummary, *, version: str) -> str:
    """
    Render the README results table: the card's score rows, under the tag.

    Args:
        summary: The seed summary, read from ``summary.json``.
        version: The package version, such as ``0.0.0``.

    Returns:
        A line naming the release's tag, then the score table, in Markdown.
    """
    lines = [
        f"Seed set results of `{git_tag(version)}`, scored by hand:",
        "",
        *_score_rows(summary.scores),
    ]

    return "\n".join(lines) + "\n"


def _release_code(summary: SeedSummary, run: RunRecord) -> CodeVersion:
    # A release run refuses a checkout with changes, so its commit is
    # exactly the code that ran.
    if not run.release or run.code is None:
        raise ReleaseCardError(
            f"run.json: run {run.run_id} is not a release run; "
            "publish the results with hangar seed run --release"
        )

    # Checked before the configuration hash, which also differs then, so
    # the error names the actual difference.
    if summary.seed_set != run.seed_set:
        raise ReleaseCardError(
            "summary.json and run.json name different seed sets: "
            f"{summary.seed_set} and {run.seed_set or 'none'}"
        )

    if summary.config_hash != run.config_hash:
        raise ReleaseCardError(
            "summary.json and run.json come from different configurations: "
            f"config hash {summary.config_hash[:SHORT_HASH]} and "
            f"{run.config_hash[:SHORT_HASH]}"
        )

    return run.code


def _fact_rows(
    summary: SeedSummary,
    run: RunRecord,
    code: CodeVersion,
    version: str,
    release_date: date,
) -> list[str]:
    models = run.models
    totals = run.totals
    questions = summary.scores.questions
    facts = [
        ("Version", version),
        ("Date", release_date.isoformat()),
        ("Git tag", f"`{git_tag(version)}`"),
        ("Commit", f"`{code.commit[:SHORT_HASH]}`"),
        ("Corpus snapshot", run.snapshot),
        (
            "Evaluation set",
            f"seed set {summary.seed_set}, {questions} questions, "
            f"SHA-256 `{summary.questions_sha256[:SHORT_HASH]}`",
        ),
        ("Configuration hash", f"`{run.config_hash[:SHORT_HASH]}`"),
        (
            "Embedding model",
            f"`{models.embedding_model}` at `{models.embedding_revision[:SHORT_HASH]}`",
        ),
        ("Language model", f"`{models.generation_model}`"),
        ("Hardware", _hardware(run.embedding_hardware)),
        ("Seed run", f"`{run.run_id}`, {totals.answers} answers"),
        ("Tokens", f"{totals.input_tokens:,} in, {totals.output_tokens:,} out"),
        (
            "Cost",
            f"${totals.cost.free_tier_usd:.4f} on the free tier, "
            f"${totals.cost.list_price_usd:.4f} at list price",
        ),
        (
            "Time",
            f"{totals.retrieval_seconds:.1f} s retrieving, "
            f"{totals.generation_seconds:.1f} s generating",
        ),
    ]

    return [f"| {name} | {value} |" for name, value in facts]


def _hardware(hardware: Hardware | None) -> str:
    # The run record holds where the seed run embedded the questions. The
    # embed stage, which may run elsewhere, records nothing.
    chunk_vectors = "the chunk vectors' hardware is not recorded"

    if hardware is None:
        return f"Not recorded for the questions; {chunk_vectors}"

    gpu = f" ({hardware.gpu})" if hardware.gpu else ""

    return f"Questions embedded on `{hardware.device}`{gpu}; {chunk_vectors}"


def _score_rows(scores: ScoreCounts) -> list[str]:
    rows = [
        ("Questions", str(scores.questions)),
        ("Retrieval", _counts(scores.retrieval)),
        ("Correctness", _counts(scores.correctness)),
        ("Citations", _counts(scores.citations)),
        ("Behaviour", _counts(scores.behaviour)),
        ("Failure cause", _counts(scores.causes)),
        (
            "Answers without a valid citation",
            _gap(scores.answers_without_valid_citation),
        ),
    ]

    return [
        "| Score | Questions per value |",
        "| --- | --- |",
        *(f"| {name} | {value} |" for name, value in rows),
    ]


def _counts(counts: dict[str, int]) -> str:
    # In the summary's order, which is the rubric's.
    return ", ".join(f"{value}: {count}" for value, count in counts.items())


def _gap(gap: CitationGap) -> str:
    if not gap.question_ids:
        return str(gap.count)

    return f"{gap.count} ({', '.join(gap.question_ids)})"
