from pathlib import Path

import pytest

from hangar.evaluation.seed import SeedQuestionsError, load_seed_questions
from tests.builders import evidence_fields, jsonl, seed_set_fields

DOCUMENT_IDS = {"example-handbook", "example-ac"}


def write(folder: Path, text: str) -> Path:
    path = folder / "questions.jsonl"
    path.write_text(text, encoding="utf-8")

    return path


def test_a_valid_seed_set_gives_its_records_in_file_order(tmp_path: Path) -> None:
    path = write(tmp_path, jsonl(*seed_set_fields()))

    questions = load_seed_questions(path, DOCUMENT_IDS)

    assert [q.id for q in questions] == [f"q-{n:04d}" for n in range(1, 51)]


def test_an_invalid_record_fails_with_the_question_id_and_field(
    tmp_path: Path,
) -> None:
    records = seed_set_fields()
    records[2]["evidence"] = [evidence_fields(grade=5)]
    path = write(tmp_path, jsonl(*records))

    with pytest.raises(SeedQuestionsError) as error:
        load_seed_questions(path, DOCUMENT_IDS)

    assert "q-0003 (line 3): evidence[0].grade: " in str(error.value)
    assert str(error.value).startswith(f"{path} is not a complete, valid seed set")


def test_an_incomplete_seed_set_fails_with_the_mix_counts(tmp_path: Path) -> None:
    path = write(tmp_path, jsonl(*seed_set_fields()[:49]))

    with pytest.raises(SeedQuestionsError, match="mix: 49 questions"):
        load_seed_questions(path, DOCUMENT_IDS)


def test_a_missing_file_fails_with_its_path(tmp_path: Path) -> None:
    path = tmp_path / "questions.jsonl"

    with pytest.raises(SeedQuestionsError, match=f"{path} is missing"):
        load_seed_questions(path, DOCUMENT_IDS)
