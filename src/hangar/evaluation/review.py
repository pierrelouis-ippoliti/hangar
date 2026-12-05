"""
The review of one seed answer: everything the scorer reads to score it by hand.

The question, its evidence, Hangar's answer, the retrieved chunks with their
text, and the question's row of the scoring sheet are written one after
another as plain text, so the review reads the same on a terminal, in
``less`` or in a file. The review is printed, never saved: it holds chunk
text, and the documents are never redistributed (ADR-0003).
"""

import textwrap
from collections.abc import Mapping, Sequence

from hangar.core.chunks import PassageRef
from hangar.core.citations import Citation
from hangar.core.questions import QuestionRecord, quote_appears
from hangar.core.records import AnswerRecord, ScoredChunkRef
from hangar.evaluation.scoring import SCORING_COLUMNS

RULE = "=" * 72

# The scoring sheet's columns after the question's ID and text.
SCORE_COLUMNS = SCORING_COLUMNS[2:]


def format_review(
    question: QuestionRecord,
    answer: AnswerRecord,
    chunk_texts: Mapping[str, str],
    row: Mapping[str, str] | None,
) -> str:
    """
    Write the review of one seed answer, for the screen.

    Args:
        question: The seed question, with its evidence and key facts.
        answer: The answer record of the question.
        chunk_texts: The text of each retrieved chunk, keyed by chunk ID.
            Every chunk of the answer record needs an entry.
        row: The question's row of the scoring sheet, or None when the
            sheet has no row for it.

    Returns:
        A rule line, then the question, its key facts, its evidence, the
        answer and its citations, the retrieved chunks in rank order with
        the evidence quotes each contains and its text, and the scoring
        row. Every empty cell of the row shows as ``(empty)``.
    """
    sections = [
        "\n".join(
            [
                RULE,
                f"{question.id}  type: {question.type}  "
                f"authority: {question.authority}  expected: {question.expected}",
            ]
        ),
        _section("Question:", [f"  {question.question}"]),
        _section("Key facts:", [f"  - {fact}" for fact in question.reference_answer]),
        _section("Evidence:", _evidence_lines(question)),
        _section(
            f"Answer (finish_reason: {answer.completion.finish_reason}):",
            [textwrap.indent(answer.completion.text, "  ")],
        ),
        _section("Citations:", [_citation_line(c) for c in answer.citations]),
        _section("Retrieved chunks:", _chunks_lines(answer, chunk_texts, question)),
        _section("Scoring row:", _row_lines(question.id, row)),
    ]

    return "\n\n".join(sections)


def _section(title: str, lines: Sequence[str]) -> str:
    return "\n".join([title, *(lines or ["  none"])])


def _evidence_lines(question: QuestionRecord) -> list[str]:
    lines = []

    for number, item in enumerate(question.evidence, start=1):
        lines.append(
            f"  {number}. {item.document_id} {item.location}, grade {item.grade}"
        )
        lines.append(f'     "{item.quote}"')

    return lines


def _citation_line(citation: Citation) -> str:
    if not citation.valid:
        return f"  [{citation.marker}] invalid, no source has this number"

    return (
        f"  [{citation.marker}] valid, chunk {citation.chunk_id}, "
        f"{citation.document_id} {_locations(citation.passages)}"
    )


def _chunks_lines(
    answer: AnswerRecord, chunk_texts: Mapping[str, str], question: QuestionRecord
) -> list[str]:
    blocks = [
        _chunk_block(rank, ref, chunk_texts[ref.chunk_id], question)
        for rank, ref in enumerate(answer.scored_chunks, start=1)
    ]

    # A blank line between two chunks.
    return ["\n\n".join(blocks)] if blocks else []


def _chunk_block(
    rank: int, ref: ScoredChunkRef, text: str, question: QuestionRecord
) -> str:
    header = (
        f"  {rank}. score {ref.score:.3f}, chunk {ref.chunk_id}, "
        f"{ref.document_id} {_locations(ref.passages)}"
    )
    found = [
        f"evidence {number} (grade {item.grade})"
        for number, item in enumerate(question.evidence, start=1)
        if quote_appears(item.quote, text)
    ]
    contains = f"contains {', '.join(found)}" if found else "contains no evidence quote"

    return "\n".join([header, f"     {contains}", "", textwrap.indent(text, "     ")])


def _locations(passages: Sequence[PassageRef]) -> str:
    # The end of each passage ID, such as p42 or s571.03, as hangar passage
    # and the evidence items write it.
    return ", ".join(passage.id.split("#", 1)[1] for passage in passages)


def _row_lines(question_id: str, row: Mapping[str, str] | None) -> list[str]:
    if row is None:
        return [f"  no row for {question_id} in the scoring sheet"]

    return [
        f"  {column}: {(row.get(column) or '').strip() or '(empty)'}"
        for column in SCORE_COLUMNS
    ]
