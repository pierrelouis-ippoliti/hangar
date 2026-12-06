from pathlib import Path

import pytest

from hangar.core.questions import QuestionRecord, read_questions
from hangar.core.records import AnswerRecord
from hangar.evaluation.summary import IncompleteScoresError, summarize_scores

# Four made-up questions, their answers and a scored sheet. q-0004 is
# unanswerable and has no evidence; q-0003 cites only an invalid marker and
# q-0004 cites nothing.
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "seed"
SHEET = (FIXTURES / "scoring.csv").read_text()


def questions() -> list[QuestionRecord]:
    records, problems = read_questions((FIXTURES / "questions.jsonl").read_text())
    assert problems == []

    return records


def answers() -> list[AnswerRecord]:
    lines = (FIXTURES / "seed-run.jsonl").read_text().splitlines()

    return [AnswerRecord.model_validate_json(line) for line in lines]


def summarize(sheet: str, tmp_path: Path) -> object:
    path = tmp_path / "scoring.csv"
    path.write_text(sheet)

    return summarize_scores(path, questions(), answers())


def problems(sheet: str, tmp_path: Path) -> str:
    with pytest.raises(IncompleteScoresError) as error:
        summarize(sheet, tmp_path)

    return str(error.value)


def test_the_summary_counts_each_score_of_each_dimension() -> None:
    scores = summarize_scores(FIXTURES / "scoring.csv", questions(), answers())

    assert scores.questions == 4
    assert scores.correctness == {"0": 1, "1": 1, "2": 2}
    assert scores.citations == {"correct": 1, "partial": 1, "wrong": 1, "none": 1}
    assert scores.behaviour == {"right": 3, "wrong": 1}


def test_a_question_without_evidence_counts_apart_from_hit_partial_and_miss() -> None:
    scores = summarize_scores(FIXTURES / "scoring.csv", questions(), answers())

    assert scores.retrieval == {"hit": 1, "partial": 1, "miss": 1, "no_evidence": 1}


def test_every_cause_is_counted_even_when_no_row_has_it() -> None:
    scores = summarize_scores(FIXTURES / "scoring.csv", questions(), answers())

    assert scores.causes == {
        "P1": 0,
        "C1": 1,
        "R1": 1,
        "R2": 0,
        "R3": 0,
        "G1": 0,
        "G2": 0,
        "G3": 0,
        "G4": 0,
        "G5": 0,
        "OK": 2,
    }


def test_a_key_fact_left_out_of_the_answer_is_counted_as_g5(tmp_path: Path) -> None:
    path = tmp_path / "scoring.csv"
    sheet = SHEET.replace(",hit,2,correct,right,OK,", ",hit,1,correct,right,G5,")
    path.write_text(sheet)

    scores = summarize_scores(path, questions(), answers())

    assert scores.causes["G5"] == 1
    assert scores.causes["OK"] == 1


def test_answers_without_a_valid_citation_are_counted_and_named() -> None:
    scores = summarize_scores(FIXTURES / "scoring.csv", questions(), answers())

    # q-0004 cites nothing too, but it expects an abstention, which has
    # nothing to cite.
    gap = scores.answers_without_valid_citation
    assert gap.count == 1
    assert gap.question_ids == ("q-0003",)


def test_a_question_that_should_ask_for_the_authority_is_not_in_the_gap() -> None:
    records = questions()
    records[2] = records[2].model_copy(update={"expected": "ask_authority"})

    scores = summarize_scores(FIXTURES / "scoring.csv", records, answers())

    assert scores.answers_without_valid_citation.count == 0


def test_spaces_around_a_score_are_ignored(tmp_path: Path) -> None:
    sheet = SHEET.replace(",hit,2,correct,", ", hit ,2 , correct,")

    assert summarize(sheet, tmp_path) == summarize_scores(
        FIXTURES / "scoring.csv", questions(), answers()
    )


def test_an_empty_cell_is_refused_with_its_question_and_column(
    tmp_path: Path,
) -> None:
    sheet = SHEET.replace(
        "q-0002,Example question two?,partial,1,",
        "q-0002,Example question two?,partial,,",
    )
    sheet = sheet.replace(",wrong,wrong,R1,", ",wrong,wrong,,")

    message = problems(sheet, tmp_path)

    assert message.startswith(f"{tmp_path / 'scoring.csv'} is not completely scored:")
    assert "q-0002: correctness is empty" in message
    assert "q-0003: cause is empty" in message


def test_an_empty_retrieval_cell_is_refused_for_a_question_with_evidence(
    tmp_path: Path,
) -> None:
    sheet = SHEET.replace("question one?,hit,", "question one?,,")

    assert "q-0001: retrieval is empty" in problems(sheet, tmp_path)


def test_a_retrieval_score_is_refused_for_a_question_without_evidence(
    tmp_path: Path,
) -> None:
    sheet = SHEET.replace("question four?,,", "question four?,miss,")

    message = problems(sheet, tmp_path)

    assert (
        "q-0004: retrieval must stay empty, as the question has no evidence" in message
    )


def test_a_value_off_the_rubric_is_refused_with_the_allowed_values(
    tmp_path: Path,
) -> None:
    sheet = SHEET.replace(",hit,2,correct,right,OK,", ",Hit,3,correct,right,X9,")

    message = problems(sheet, tmp_path)

    assert "q-0001: retrieval 'Hit' is not one of hit, partial, miss" in message
    assert "q-0001: correctness '3' is not one of 0, 1, 2" in message
    assert (
        "q-0001: cause 'X9' is not one of P1, C1, R1, R2, R3, G1, G2, G3, G4, G5, OK"
        in message
    )


def test_missing_unknown_and_repeated_rows_are_refused(tmp_path: Path) -> None:
    lines = SHEET.splitlines()
    # q-0003 is dropped, q-0001 repeated and a made-up q-0009 added.
    sheet = "\n".join(
        [*lines[:3], lines[1], lines[4], lines[4].replace("q-0004", "q-0009")]
    )

    message = problems(sheet, tmp_path)

    assert "q-0003: no row in the sheet" in message
    assert "q-0001: more than one row" in message
    assert "q-0009: not a seed question" in message


@pytest.mark.parametrize("column", ["question_id", "behaviour"])
def test_a_missing_column_is_refused(tmp_path: Path, column: str) -> None:
    sheet = SHEET.replace(column, "renamed", 1)

    assert f"the sheet has no {column} column" in problems(sheet, tmp_path)


def test_the_notes_column_may_stay_empty() -> None:
    # The fixture leaves notes empty on three rows, and is complete.
    scores = summarize_scores(FIXTURES / "scoring.csv", questions(), answers())

    assert scores.questions == 4
