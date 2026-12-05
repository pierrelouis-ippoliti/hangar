"""
The scoring sheet: one row per seed question, scored by hand on the rubric.

The rubric of #32 has five dimensions: retrieval, correctness, citations,
behaviour and the cause of a failure. The sheet has one column for each,
after the question's ID and text, and a last column for notes. A seed run
writes the sheet empty, apart from a proposal in the retrieval column; the
scorer confirms or corrects it.
"""

import csv
import io
from collections.abc import Mapping, Sequence
from typing import Literal

from hangar.core.questions import QuestionRecord, quote_appears

SCORING_COLUMNS = (
    "question_id",
    "question",
    "retrieval",
    "correctness",
    "citations",
    "behaviour",
    "cause",
    "notes",
)

# The columns only the scorer fills in.
HAND_COLUMNS = ("correctness", "citations", "behaviour", "cause", "notes")

RetrievalScore = Literal["hit", "partial", "miss"]


def propose_retrieval(
    question: QuestionRecord, chunk_texts: Sequence[str]
) -> RetrievalScore | None:
    """
    Propose the retrieval score of a question from the text of its chunks.

    Each evidence quote is searched for in each chunk with the whitespace
    rule of ``quote_appears``. A quote is searched for in one chunk at a
    time, so a quote cut across two chunks is not found.

    Args:
        question: The seed question, with its evidence.
        chunk_texts: The text of each chunk retrieved for the question.

    Returns:
        ``hit`` if a chunk holds a grade-2 quote, ``partial`` if chunks hold
        only grade-1 quotes, ``miss`` if no chunk holds a quote, or None for
        a question without evidence, which the scorer scores alone.
    """
    if not question.evidence:
        return None

    found = {
        item.grade
        for item in question.evidence
        if any(quote_appears(item.quote, text) for text in chunk_texts)
    }

    if 2 in found:
        return "hit"

    if 1 in found:
        return "partial"

    return "miss"


def scoring_sheet(
    questions: Sequence[QuestionRecord], retrieved: Mapping[str, Sequence[str]]
) -> str:
    """
    Write the scoring sheet of a seed run, empty but for the retrieval proposals.

    Args:
        questions: The seed questions, in the order of the sheet's rows.
        retrieved: The text of each chunk retrieved for a question, keyed by
            question ID. Every question needs an entry.

    Returns:
        The sheet as CSV text with a header row, its lines ending in a
        plain line feed so git shows clean diffs. The retrieval cell is
        empty for a question without evidence.
    """
    sheet = io.StringIO()
    writer = csv.DictWriter(sheet, fieldnames=SCORING_COLUMNS, lineterminator="\n")
    writer.writeheader()

    for question in questions:
        proposal = propose_retrieval(question, retrieved[question.id])
        writer.writerow(
            {
                "question_id": question.id,
                "question": question.question,
                "retrieval": proposal or "",
            }
        )

    return sheet.getvalue()


def hand_scored_rows(sheet: str, proposed: str) -> list[str]:
    """
    Find the rows of a scoring sheet that hold scores given by hand.

    A row is scored by hand when one of its hand columns holds more than
    spaces, or when its retrieval cell differs from the proposal, which
    means the scorer corrected it.

    Args:
        sheet: The CSV text of the sheet to check, such as the committed
            ``scoring.csv``.
        proposed: The CSV text of the sheet as a seed run writes it, with
            only the retrieval proposals filled.

    Returns:
        The question IDs of the rows scored by hand, in sheet order.
    """
    proposals = {row["question_id"]: row["retrieval"] for row in _rows(proposed)}

    return [
        row["question_id"]
        for row in _rows(sheet)
        if any((row.get(column) or "").strip() for column in HAND_COLUMNS)
        or (row.get("retrieval") or "") != proposals.get(row["question_id"], "")
    ]


def scoring_rows(sheet: str) -> dict[str, dict[str, str]]:
    """
    Read the rows of a scoring sheet, keyed by question ID.

    Args:
        sheet: The CSV text of the sheet, such as ``scoring.csv``.

    Returns:
        Each row as a mapping from column name to cell text, in sheet
        order. When a question has more than one row, the last one wins.
    """
    return {row["question_id"]: row for row in _rows(sheet)}


def _rows(sheet: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(sheet)))
