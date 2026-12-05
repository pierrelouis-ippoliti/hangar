from hangar.core.questions import QuestionRecord, read_questions
from hangar.core.records import AnswerRecord
from hangar.evaluation.review import format_review
from hangar.evaluation.scoring import scoring_rows
from tests.builders import SEED_FIXTURES, seed_answers

# The one chunk every fixture answer retrieved, with made-up text that
# holds the evidence quote of q-0001 but not those of q-0002 and q-0003.
CHUNK_ID = "14fc6d8d0d461249"
CHUNK_TEXTS = {CHUNK_ID: "Before. Example sentence one.\nAfter."}


def fixture_question(question_id: str) -> QuestionRecord:
    questions, problems = read_questions(
        (SEED_FIXTURES / "questions.jsonl").read_text()
    )
    assert problems == []

    return next(q for q in questions if q.id == question_id)


def fixture_answer(question_id: str) -> AnswerRecord:
    return next(a for a in seed_answers() if a.question_id == question_id)


def review(question_id: str) -> str:
    rows = scoring_rows((SEED_FIXTURES / "scoring.csv").read_text())

    return format_review(
        fixture_question(question_id),
        fixture_answer(question_id),
        CHUNK_TEXTS,
        rows.get(question_id),
    )


def test_a_review_shows_the_question_answer_chunks_and_scores_in_order() -> None:
    assert review("q-0001") == "\n".join(
        [
            "=" * 72,
            "q-0001  type: lookup  authority: FAA  expected: answer",
            "",
            "Question:",
            "  Example question one?",
            "",
            "Key facts:",
            "  - Example key fact.",
            "",
            "Evidence:",
            "  1. example-handbook p2, grade 2",
            '     "Example sentence one."',
            "",
            "Answer (finish_reason: stop):",
            "  Torque the bolt to 25 inch-pounds [1].",
            "",
            "Citations:",
            f"  [1] valid, chunk {CHUNK_ID}, example-handbook p1",
            "",
            "Retrieved chunks:",
            f"  1. score 0.710, chunk {CHUNK_ID}, example-handbook p1",
            "     contains evidence 1 (grade 2)",
            "",
            "     Before. Example sentence one.",
            "     After.",
            "",
            "Scoring row:",
            "  retrieval: hit",
            "  correctness: 2",
            "  citations: correct",
            "  behaviour: right",
            "  cause: OK",
            "  notes: (empty)",
        ]
    )


def test_an_invalid_citation_is_shown_without_a_chunk() -> None:
    assert "  [7] invalid, no source has this number\n" in review("q-0003")


def test_a_chunk_without_any_quote_says_so() -> None:
    assert "     contains no evidence quote\n" in review("q-0003")


def test_a_question_without_evidence_or_citations_shows_none() -> None:
    text = review("q-0004")

    assert "Evidence:\n  none\n" in text
    assert "Citations:\n  none\n" in text
    assert "  retrieval: (empty)\n" in text


def test_a_question_without_a_scoring_row_says_so() -> None:
    text = format_review(
        fixture_question("q-0001"), fixture_answer("q-0001"), CHUNK_TEXTS, None
    )

    assert text.endswith("Scoring row:\n  no row for q-0001 in the scoring sheet")


def test_every_ranked_chunk_shows_its_passages_as_locations() -> None:
    answer = fixture_answer("q-0001")
    first = answer.scored_chunks[0]
    second = first.model_copy(
        update={
            "chunk_id": "0" * 16,
            "score": 0.5,
            "passages": (
                first.passages[0],
                first.passages[0].model_copy(update={"id": "example-handbook#p2"}),
            ),
        }
    )
    answer = answer.model_copy(update={"scored_chunks": (first, second)})
    texts = {**CHUNK_TEXTS, "0" * 16: "Other text."}

    text = format_review(fixture_question("q-0001"), answer, texts, None)

    assert f"  2. score 0.500, chunk {'0' * 16}, example-handbook p1, p2\n" in text
    assert "     Other text.\n" in text
