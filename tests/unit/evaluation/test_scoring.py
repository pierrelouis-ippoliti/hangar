import csv
import io
from typing import Any

import pytest

from hangar.core.questions import QuestionRecord
from hangar.evaluation.scoring import (
    SCORING_COLUMNS,
    hand_scored_rows,
    propose_retrieval,
    scoring_rows,
    scoring_sheet,
)
from tests.builders import evidence_fields, question_fields

ANSWER = "The example torque is 25 inch-pounds."
HELP = "Torque values are listed in the example table."


def question(**changes: Any) -> QuestionRecord:
    return QuestionRecord.model_validate(question_fields(**changes))


def graded(**changes: Any) -> QuestionRecord:
    """A question with a grade-2 quote ANSWER and a grade-1 quote HELP."""
    return question(
        evidence=[
            evidence_fields(quote=ANSWER, grade=2),
            evidence_fields(quote=HELP, grade=1),
        ],
        **changes,
    )


def unanswerable(**changes: Any) -> QuestionRecord:
    return question(
        type="unanswerable", authority="none", expected="abstain", **changes
    )


def test_a_chunk_holding_a_grade_2_quote_is_a_hit() -> None:
    texts = ["Nothing here.", f"Some text. {ANSWER} More text."]

    assert propose_retrieval(graded(), texts) == "hit"


def test_only_a_grade_1_quote_found_is_partial() -> None:
    assert propose_retrieval(graded(), [f"Before. {HELP}"]) == "partial"


def test_no_quote_found_is_a_miss() -> None:
    assert propose_retrieval(graded(), ["Nothing here.", "Nor here."]) == "miss"


def test_no_chunks_is_a_miss() -> None:
    assert propose_retrieval(graded(), []) == "miss"


def test_whitespace_and_line_breaks_may_differ() -> None:
    text = "The example torque is\n25   inch-pounds."

    assert propose_retrieval(graded(), [text]) == "hit"


def test_case_must_match() -> None:
    assert propose_retrieval(graded(), [ANSWER.upper()]) == "miss"


def test_a_quote_cut_across_two_chunks_is_not_found() -> None:
    # The scorer sees the miss and records cause C1 by hand.
    texts = ["The example torque is", "25 inch-pounds."]

    assert propose_retrieval(graded(), texts) == "miss"


def test_a_question_without_evidence_gets_no_proposal() -> None:
    assert propose_retrieval(unanswerable(evidence=[]), [ANSWER]) is None


def test_an_unanswerable_question_with_evidence_gets_a_proposal() -> None:
    abstain = unanswerable(evidence=[evidence_fields(quote=HELP, grade=1)])

    assert propose_retrieval(abstain, [HELP]) == "partial"


def rows(sheet: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(sheet)))


def test_the_sheet_has_one_column_per_rubric_dimension() -> None:
    header = scoring_sheet([], {}).splitlines()[0]

    assert header.split(",") == list(SCORING_COLUMNS)
    assert SCORING_COLUMNS == (
        "question_id",
        "question",
        "retrieval",
        "correctness",
        "citations",
        "behaviour",
        "cause",
        "notes",
    )


def test_the_sheet_has_one_row_per_question_with_only_retrieval_filled() -> None:
    questions = [
        graded(id="q-0001", question="How tight, in inch-pounds?"),
        graded(id="q-0002"),
        unanswerable(id="q-0003", evidence=[]),
    ]
    retrieved = {"q-0001": [ANSWER], "q-0002": ["Nothing."], "q-0003": [ANSWER]}

    sheet = rows(scoring_sheet(questions, retrieved))

    assert [row["question_id"] for row in sheet] == ["q-0001", "q-0002", "q-0003"]
    assert sheet[0]["question"] == "How tight, in inch-pounds?"
    assert [row["retrieval"] for row in sheet] == ["hit", "miss", ""]

    for row in sheet:
        for column in ("correctness", "citations", "behaviour", "cause", "notes"):
            assert row[column] == ""


def test_the_sheet_uses_plain_line_breaks() -> None:
    sheet = scoring_sheet([graded()], {"q-0001": [ANSWER]})

    assert "\r" not in sheet
    assert sheet.endswith("\n")


def proposed_sheet() -> str:
    questions = [graded(id="q-0001"), graded(id="q-0002")]

    return scoring_sheet(questions, {"q-0001": [ANSWER], "q-0002": ["Nothing."]})


def filled(sheet: str, question_id: str, column: str, value: str) -> str:
    table = rows(sheet)
    next(row for row in table if row["question_id"] == question_id)[column] = value
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=SCORING_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(table)

    return out.getvalue()


def test_a_sheet_as_the_run_wrote_it_has_no_hand_scores() -> None:
    assert hand_scored_rows(proposed_sheet(), proposed_sheet()) == []


@pytest.mark.parametrize(
    "column", ["correctness", "citations", "behaviour", "cause", "notes"]
)
def test_a_filled_hand_column_is_a_hand_score(column: str) -> None:
    sheet = filled(proposed_sheet(), "q-0002", column, "x")

    assert hand_scored_rows(sheet, proposed_sheet()) == ["q-0002"]


def test_a_changed_retrieval_proposal_is_a_hand_score() -> None:
    sheet = filled(proposed_sheet(), "q-0001", "retrieval", "partial")

    assert hand_scored_rows(sheet, proposed_sheet()) == ["q-0001"]


def test_a_cell_of_only_spaces_is_not_a_hand_score() -> None:
    sheet = filled(proposed_sheet(), "q-0001", "notes", "  ")

    assert hand_scored_rows(sheet, proposed_sheet()) == []


def test_scoring_rows_are_keyed_by_question_id() -> None:
    sheet = filled(proposed_sheet(), "q-0002", "cause", "R1")

    rows = scoring_rows(sheet)

    assert list(rows) == ["q-0001", "q-0002"]
    assert rows["q-0002"]["cause"] == "R1"
    assert rows["q-0001"]["cause"] == ""
