"""
The seed summary: the totals of a scoring sheet scored by hand.

It counts the rows of each score on each rubric dimension of #32, and of
each failure cause. It also counts the answers without a valid citation,
from the answer records, so the gap is visible next to the scores. Only
questions that expect an answer count: an abstention, or a reply asking
which authority applies, has nothing to cite, and the behaviour column
already judges it. Every
value of each scale is listed, zeros included, so summaries of later
versions compare key by key.

A sheet is summarized only when it is complete: every row of the seed set
is there once, and every cell but ``notes`` holds a value of the rubric.
The one exception is the retrieval cell of a question without evidence,
which stays empty, since hit, partial and miss all measure evidence. Those
questions are counted as ``no_evidence``.
"""

import csv
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt

from hangar.core.chunks import Sha256
from hangar.core.errors import HangarError
from hangar.core.questions import QuestionRecord
from hangar.core.records import AnswerRecord

RETRIEVAL_SCORES = ("hit", "partial", "miss")
NO_EVIDENCE = "no_evidence"

# The values each scored column accepts, in the rubric's order.
SCALES: dict[str, tuple[str, ...]] = {
    "retrieval": RETRIEVAL_SCORES,
    "correctness": ("0", "1", "2"),
    "citations": ("correct", "partial", "wrong", "none"),
    "behaviour": ("right", "wrong"),
    "cause": ("P1", "C1", "R1", "R2", "R3", "G1", "G2", "G3", "G4", "G5", "OK"),
}


# The columns a sheet needs. ``question`` and ``notes`` help the scorer but
# hold no score.
REQUIRED_COLUMNS = ("question_id", *SCALES)


class IncompleteScoresError(HangarError):
    """A scoring sheet with a row or a cell missing, or a value off the rubric."""


class SummaryModel(BaseModel):
    """
    A part of the seed summary: frozen, and with no unknown fields.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")


class CitationGap(SummaryModel):
    """
    The answers that should cite a source but hold no valid citation.

    Attributes:
        count: How many answers to questions that expect an answer hold
            no valid citation.
        question_ids: Their question IDs, in the order of the answers.
    """

    count: NonNegativeInt
    question_ids: tuple[str, ...]


class ScoreCounts(SummaryModel):
    """
    The counts of a complete scoring sheet.

    Attributes:
        questions: How many questions the sheet scores.
        retrieval: The rows per retrieval score, and ``no_evidence`` for
            the questions without evidence.
        correctness: The rows per correctness score, ``0`` to ``2``.
        citations: The rows per citations score.
        behaviour: The rows per behaviour score.
        causes: The rows per failure cause, ``OK`` included.
        answers_without_valid_citation: The answers to questions that
            expect an answer that hold no valid citation, as the answer
            records show them.
    """

    questions: NonNegativeInt
    retrieval: dict[str, NonNegativeInt]
    correctness: dict[str, NonNegativeInt]
    citations: dict[str, NonNegativeInt]
    behaviour: dict[str, NonNegativeInt]
    causes: dict[str, NonNegativeInt]
    answers_without_valid_citation: CitationGap


class SeedSummary(SummaryModel):
    """
    The seed summary as it is committed: the counts and where they come from.

    It holds no time, run ID or commit, so summarizing the same files again
    writes the same summary. The run ID is in ``run.json``, next to it.

    Attributes:
        config_hash: The hash of the pipeline configuration.
        seed_set: The name of the seed set, such as ``s1``, from the
            pipeline configuration.
        questions_sha256: The SHA-256 of the seed questions file.
        answers_sha256: The SHA-256 of ``seed-run.jsonl``.
        scoring_sha256: The SHA-256 of ``scoring.csv``.
        scores: The counts.
    """

    config_hash: Sha256
    seed_set: str = Field(min_length=1)
    questions_sha256: Sha256
    answers_sha256: Sha256
    scoring_sha256: Sha256
    scores: ScoreCounts


def summarize_scores(
    sheet: Path,
    questions: Sequence[QuestionRecord],
    answers: Sequence[AnswerRecord],
) -> ScoreCounts:
    """
    Count the scores of a complete scoring sheet.

    Spaces around a cell's value are ignored; nothing else may differ from
    the rubric, case included.

    Args:
        sheet: The scoring sheet, such as ``results/v0/scoring.csv``.
        questions: The seed questions, which give the rows the sheet must
            have and whether each question has evidence.
        answers: The answer records of the seed run.

    Returns:
        The counts.

    Raises:
        IncompleteScoresError: If the sheet lacks a column, a row or a
            score, or holds a value off the rubric. The message names the
            file and lists every problem, each starting with its question
            ID, such as ``q-0003: cause is empty``.
    """
    with sheet.open(newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        rows = [_stripped(row) for row in reader]
        columns = reader.fieldnames or []

    missing_columns = [c for c in REQUIRED_COLUMNS if c not in columns]

    if missing_columns:
        _refuse(
            sheet, [f"the sheet has no {column} column" for column in missing_columns]
        )

    problems = _row_problems(rows, questions)

    if problems:
        _refuse(sheet, problems)

    return _count(rows, _citation_gap(questions, answers))


def _stripped(row: dict[str | None, str | None]) -> dict[str, str]:
    # Cells beyond the header sit under the key None; they are left out.
    return {
        column: (value or "").strip()
        for column, value in row.items()
        if column is not None
    }


def _refuse(sheet: Path, problems: list[str]) -> NoReturn:
    listed = "\n".join(f"  {problem}" for problem in problems)

    raise IncompleteScoresError(f"{sheet} is not completely scored:\n{listed}")


def _row_problems(
    rows: Sequence[dict[str, str]], questions: Sequence[QuestionRecord]
) -> list[str]:
    has_evidence = {question.id: bool(question.evidence) for question in questions}
    seen: Counter[str] = Counter()
    problems = []

    for row in rows:
        question_id = row["question_id"]
        seen[question_id] += 1

        if question_id not in has_evidence:
            problems.append(f"{question_id}: not a seed question")
        elif seen[question_id] == 2:
            problems.append(f"{question_id}: more than one row")
        elif seen[question_id] == 1:
            problems += _cell_problems(row, has_evidence[question_id])

    problems += [
        f"{question_id}: no row in the sheet"
        for question_id in has_evidence
        if question_id not in seen
    ]

    return problems


def _cell_problems(row: dict[str, str], has_evidence: bool) -> list[str]:
    question_id = row["question_id"]
    problems = []

    for column, scale in SCALES.items():
        value = row[column]

        if column == "retrieval" and not has_evidence:
            if value:
                problems.append(
                    f"{question_id}: retrieval must stay empty, "
                    "as the question has no evidence"
                )
        elif not value:
            problems.append(f"{question_id}: {column} is empty")
        elif value not in scale:
            problems.append(
                f"{question_id}: {column} '{value}' is not one of {', '.join(scale)}"
            )

    return problems


def _citation_gap(
    questions: Sequence[QuestionRecord], answers: Sequence[AnswerRecord]
) -> CitationGap:
    expect_answer = {q.id for q in questions if q.expected == "answer"}
    without_citation = tuple(
        str(answer.question_id)
        for answer in answers
        if answer.question_id in expect_answer
        and not any(citation.valid for citation in answer.citations)
    )

    return CitationGap(count=len(without_citation), question_ids=without_citation)


def _count(rows: Sequence[dict[str, str]], citation_gap: CitationGap) -> ScoreCounts:
    retrieval = Counter(row["retrieval"] or NO_EVIDENCE for row in rows)

    return ScoreCounts(
        questions=len(rows),
        retrieval={
            score: retrieval[score] for score in (*RETRIEVAL_SCORES, NO_EVIDENCE)
        },
        correctness=_counts(rows, "correctness"),
        citations=_counts(rows, "citations"),
        behaviour=_counts(rows, "behaviour"),
        causes=_counts(rows, "cause"),
        answers_without_valid_citation=citation_gap,
    )


def _counts(rows: Sequence[dict[str, str]], column: str) -> dict[str, int]:
    tally = Counter(row[column] for row in rows)

    return {value: tally[value] for value in SCALES[column]}
