import csv
import shutil
from pathlib import Path

import pytest

from hangar.core.errors import ConfigError
from hangar.core.records import AnswerRecord, RunRecord
from hangar.evaluation.seed import SeedQuestionsError
from hangar.generation.llm import FakeLlmClient
from hangar.pipelines.runs import ReleaseError
from hangar.pipelines.seed import ScoresWouldBeLostError, run_seed
from hangar.retrieval.retriever import FixedRetriever
from tests.builders import RUN_ID, chunk, jsonl, seed_set_fields
from tests.fixture_corpus import ROOT, FixtureCorpus

OTHER_RUN_ID = "20261125T130000Z-1a2b3c4d"
SEED_FILES = ("seed-run.jsonl", "run.json", "scoring.csv")

# The default evidence quote of the question builders, so every answerable
# question finds its grade-2 quote in the first chunk.
RETRIEVER = FixedRetriever(
    [chunk("Before. An example sentence. After."), chunk("Other text.", start=40)]
)


@pytest.fixture
def workspace(fixture_corpus: FixtureCorpus, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temporary folder with a complete, made-up seed set."""
    # From the repository root, the seed run finds prompts/ and the git commit.
    monkeypatch.chdir(ROOT)
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    (fixture_corpus.folder / "questions.jsonl").write_text(jsonl(*seed_set_fields()))

    return fixture_corpus.folder


def seed(
    fixture_corpus: FixtureCorpus,
    run_id: str = RUN_ID,
    *,
    release: bool = False,
) -> Path:
    results = fixture_corpus.folder / "results"
    run_seed(
        fixture_corpus.settings(),
        fixture_corpus.config(),
        run_id,
        release=release,
        questions_path=fixture_corpus.folder / "questions.jsonl",
        results_dir=results,
        retriever=RETRIEVER,
        llm=FakeLlmClient(),
    )

    return results / "v0"


def read_answers(folder: Path) -> list[AnswerRecord]:
    lines = (folder / "seed-run.jsonl").read_text().splitlines()

    return [AnswerRecord.model_validate_json(line) for line in lines]


def read_sheet(folder: Path) -> list[dict[str, str]]:
    with (folder / "scoring.csv").open(newline="") as sheet:
        return list(csv.DictReader(sheet))


def test_every_question_is_answered_in_order_into_the_results_folder(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    results = seed(fixture_corpus)

    answers = read_answers(results)
    run = RunRecord.model_validate_json((results / "run.json").read_text())
    assert [a.question_id for a in answers] == [f"q-{n:04d}" for n in range(1, 51)]
    assert {a.run_id for a in answers} == {run.run_id} == {RUN_ID}
    assert run.totals.answers == 50
    assert run.release is False


def test_the_scoring_sheet_has_a_row_per_question_and_proposes_retrieval(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    sheet = read_sheet(seed(fixture_corpus))

    assert [row["question_id"] for row in sheet] == [f"q-{n:04d}" for n in range(1, 51)]
    # The last five are unanswerable and have no evidence.
    assert [row["retrieval"] for row in sheet] == ["hit"] * 45 + [""] * 5
    assert {row["correctness"] for row in sheet} == {""}


def test_the_run_folder_keeps_the_same_files(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    results = seed(fixture_corpus)

    run_folder = fixture_corpus.data_dir / "runs" / RUN_ID
    for name in SEED_FILES:
        assert (run_folder / name).read_bytes() == (results / name).read_bytes()


def test_a_new_run_replaces_the_published_files(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    seed(fixture_corpus)
    results = seed(fixture_corpus, OTHER_RUN_ID)

    assert {a.run_id for a in read_answers(results)} == {OTHER_RUN_ID}
    assert len(read_sheet(results)) == 50


def write_sheet(folder: Path, rows: list[dict[str, str]]) -> None:
    with (folder / "scoring.csv").open("w", newline="") as sheet:
        writer = csv.DictWriter(sheet, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.parametrize(
    ("column", "value"), [("correctness", "2"), ("notes", "x"), ("retrieval", "miss")]
)
def test_a_new_run_refuses_to_replace_a_sheet_scored_by_hand(
    fixture_corpus: FixtureCorpus, workspace: Path, column: str, value: str
) -> None:
    results = seed(fixture_corpus)
    rows = read_sheet(results)
    rows[1][column] = value
    write_sheet(results, rows)
    before = {name: (results / name).read_bytes() for name in SEED_FILES}

    with pytest.raises(ScoresWouldBeLostError) as error:
        seed(fixture_corpus, OTHER_RUN_ID)

    message = str(error.value)
    assert str(results / "scoring.csv") in message
    assert "q-0002" in message
    assert "commit or move it" in message
    assert {name: (results / name).read_bytes() for name in SEED_FILES} == before


def test_an_invalid_question_stops_the_run_before_any_answer(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    records = seed_set_fields()
    records[3]["type"] = "trivia"
    (workspace / "questions.jsonl").write_text(jsonl(*records))

    with pytest.raises(SeedQuestionsError, match=r"q-0004 \(line 4\): type: "):
        seed(fixture_corpus)

    assert not (fixture_corpus.data_dir / "runs").exists()
    assert not (workspace / "results").exists()


def test_a_release_run_outside_a_git_checkout_writes_nothing(
    fixture_corpus: FixtureCorpus, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The temporary folder is not a git checkout, so the commit is unknown.
    shutil.copytree(ROOT / "prompts", workspace / "prompts")
    monkeypatch.chdir(workspace)

    with pytest.raises(ReleaseError, match="not a git checkout"):
        seed(fixture_corpus, release=True)

    assert not (workspace / "results").exists()
    assert not (fixture_corpus.data_dir / "runs").exists()


def test_a_missing_api_key_stops_the_run_before_anything_is_read(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    (workspace / "questions.jsonl").unlink()

    # No language model client is given, so the configured one needs the key.
    with pytest.raises(ConfigError, match="MISTRAL_API_KEY"):
        run_seed(
            fixture_corpus.settings(),
            fixture_corpus.config(),
            RUN_ID,
            questions_path=workspace / "questions.jsonl",
            results_dir=workspace / "results",
            retriever=RETRIEVER,
        )
