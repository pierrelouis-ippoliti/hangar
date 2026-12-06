import csv
import logging
import shutil
from pathlib import Path
from typing import Any

import pytest

from hangar.core.chunks import chunker_id
from hangar.core.errors import ConfigError
from hangar.core.provenance import CodeVersion
from hangar.core.records import AnswerRecord, RunRecord
from hangar.evaluation.seed import SeedQuestionsError
from hangar.evaluation.summary import IncompleteScoresError, SeedSummary
from hangar.files import file_sha256
from hangar.generation.llm import FakeLlmClient
from hangar.pipelines.provenance import code_version
from hangar.pipelines.runs import ReleaseError
from hangar.pipelines.seed import (
    NotAReleaseRunError,
    SeedResultsMissingError,
    SeedReviewError,
    review_seed,
    run_seed,
    summarize_seed,
)
from hangar.retrieval.retriever import FixedRetriever
from tests.builders import RUN_ID, chunk, jsonl, seed_set_fields
from tests.fixture_corpus import ROOT, FixtureCorpus

OTHER_RUN_ID = "20261125T130000Z-1a2b3c4d"
SEED_FILES = ("seed-run.jsonl", "run.json", "scoring.csv")
CLEAN = CodeVersion(commit="0123456789" * 4, dirty=False)

# The default evidence quote of the question builders, so every answerable
# question finds its grade-2 quote in the first chunk.
CHUNKS = [chunk("Before. An example sentence. After."), chunk("Other text.", start=40)]
RETRIEVER = FixedRetriever(CHUNKS)


@pytest.fixture
def workspace(fixture_corpus: FixtureCorpus, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temporary folder with a complete, made-up seed set, in a clean checkout."""
    # From the repository root, the seed run finds prompts/. The checkout
    # being worked on is often dirty, so its code version is replaced.
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr("hangar.pipelines.seed.code_version", lambda _: CLEAN)
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    (fixture_corpus.folder / "questions.jsonl").write_text(jsonl(*seed_set_fields()))

    return fixture_corpus.folder


def seed(
    fixture_corpus: FixtureCorpus,
    run_id: str = RUN_ID,
    *,
    release: bool = True,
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
    assert run.release is True
    assert run.code == CLEAN
    assert run.seed_set == "s1"
    # The fixed retriever has no embedding model.
    assert run.embedding_hardware is None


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


def test_a_run_without_release_keeps_its_files_in_its_run_folder(
    fixture_corpus: FixtureCorpus, workspace: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="hangar.pipelines.seed")

    seed(fixture_corpus, release=False)

    run_folder = fixture_corpus.data_dir / "runs" / RUN_ID
    assert all((run_folder / name).is_file() for name in SEED_FILES)
    assert not (workspace / "results").exists()
    assert f"not a release run, so its files stay in {run_folder}" in caplog.text


def test_a_run_without_release_leaves_a_scored_sheet_alone(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    results = seed(fixture_corpus)
    score_every_row(results)
    before = {name: (results / name).read_bytes() for name in SEED_FILES}

    seed(fixture_corpus, OTHER_RUN_ID, release=False)

    assert {name: (results / name).read_bytes() for name in SEED_FILES} == before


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
def test_a_new_run_keeps_a_sheet_scored_by_hand_and_its_own_files_in_its_run_folder(
    fixture_corpus: FixtureCorpus,
    workspace: Path,
    caplog: pytest.LogCaptureFixture,
    column: str,
    value: str,
) -> None:
    results = seed(fixture_corpus)
    rows = read_sheet(results)
    rows[1][column] = value
    write_sheet(results, rows)
    before = {name: (results / name).read_bytes() for name in SEED_FILES}
    caplog.set_level(logging.INFO, logger="hangar.pipelines.seed")

    seed(fixture_corpus, OTHER_RUN_ID)

    run_folder = fixture_corpus.data_dir / "runs" / OTHER_RUN_ID
    assert {name: (results / name).read_bytes() for name in SEED_FILES} == before
    assert all((run_folder / name).is_file() for name in SEED_FILES)
    assert (
        f"{results / 'scoring.csv'} is scored by hand (1 of 50 rows), so the "
        f"published results in {results} were kept and this run was not "
        f"published; its files are in {run_folder}. To replace the published "
        f"results, move the scored sheet out of {results} first"
    ) in caplog.text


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
    monkeypatch.setattr("hangar.pipelines.seed.code_version", code_version)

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


def score_every_row(results: Path) -> None:
    rows = read_sheet(results)

    for row in rows:
        row.update(correctness="2", citations="correct", behaviour="right", cause="OK")

    write_sheet(results, rows)


def summarize(fixture_corpus: FixtureCorpus) -> None:
    summarize_seed(
        fixture_corpus.config(),
        questions_path=fixture_corpus.folder / "questions.jsonl",
        results_dir=fixture_corpus.folder / "results",
    )


def test_the_summary_of_a_scored_sheet_goes_next_to_it(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    results = seed(fixture_corpus)
    score_every_row(results)

    summarize(fixture_corpus)

    summary = SeedSummary.model_validate_json((results / "summary.json").read_text())
    assert summary.seed_set == "s1"
    assert summary.scores.questions == 50
    # The last five questions are unanswerable and have no evidence.
    assert summary.scores.retrieval == {
        "hit": 45,
        "partial": 0,
        "miss": 0,
        "no_evidence": 5,
    }
    assert summary.scores.causes["OK"] == 50
    assert summary.scoring_sha256 == file_sha256(results / "scoring.csv")
    assert summary.answers_sha256 == file_sha256(results / "seed-run.jsonl")
    assert summary.questions_sha256 == file_sha256(workspace / "questions.jsonl")


def test_summarizing_the_same_files_again_writes_the_same_summary(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    results = seed(fixture_corpus)
    score_every_row(results)

    summarize(fixture_corpus)
    first = (results / "summary.json").read_bytes()
    summarize(fixture_corpus)

    assert (results / "summary.json").read_bytes() == first


def test_an_unscored_sheet_is_refused_and_no_summary_is_written(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    results = seed(fixture_corpus)

    with pytest.raises(IncompleteScoresError, match="q-0001: correctness is empty"):
        summarize(fixture_corpus)

    assert not (results / "summary.json").exists()


def test_a_summary_without_seed_results_names_the_missing_file(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    sheet = workspace / "results" / "v0" / "scoring.csv"

    with pytest.raises(SeedResultsMissingError, match=f"{sheet} is missing"):
        summarize(fixture_corpus)


def test_a_summary_without_a_run_record_names_the_missing_file(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    results = seed(fixture_corpus)
    score_every_row(results)
    (results / "run.json").unlink()

    with pytest.raises(SeedResultsMissingError, match=f"{results / 'run.json'} is"):
        summarize(fixture_corpus)

    assert not (results / "summary.json").exists()


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"release": False}, "not a release run"),
        ({"code": CLEAN.model_copy(update={"dirty": True})}, "dirty checkout"),
        ({"code": None}, "no known commit"),
    ],
)
def test_a_summary_of_results_not_from_a_clean_release_run_is_refused(
    fixture_corpus: FixtureCorpus,
    workspace: Path,
    change: dict[str, Any],
    reason: str,
) -> None:
    results = seed(fixture_corpus)
    score_every_row(results)
    run_file = results / "run.json"
    run = RunRecord.model_validate_json(run_file.read_text())
    run_file.write_text(run.model_copy(update=change).model_dump_json())

    with pytest.raises(NotAReleaseRunError) as error:
        summarize(fixture_corpus)

    assert str(run_file) in str(error.value)
    assert reason in str(error.value)
    assert "hangar seed run --release" in str(error.value)
    assert not (results / "summary.json").exists()


def write_chunks(fixture_corpus: FixtureCorpus) -> Path:
    """Write the retriever's chunks where hangar chunk writes them."""
    config = fixture_corpus.config()
    folder = (
        fixture_corpus.settings().data_dir
        / "chunks"
        / config.corpus.snapshot
        / chunker_id(config.chunking)
    )
    folder.mkdir(parents=True)
    path = folder / "chunks.jsonl"
    path.write_text("\n".join(c.model_dump_json() for c in CHUNKS))

    return path


def review(fixture_corpus: FixtureCorpus, question_id: str | None) -> str:
    return review_seed(
        fixture_corpus.settings(),
        fixture_corpus.config(),
        question_id,
        questions_path=fixture_corpus.folder / "questions.jsonl",
        results_dir=fixture_corpus.folder / "results",
    )


def every_file(folder: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def test_a_review_shows_one_question_with_its_chunk_text_and_writes_nothing(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    seed(fixture_corpus)
    write_chunks(fixture_corpus)
    before = every_file(workspace)

    text = review(fixture_corpus, "q-0002")

    assert text.splitlines()[1].startswith("q-0002  type: lookup")
    assert "     Before. An example sentence. After.\n" in text
    assert "     contains evidence 1 (grade 2)\n" in text
    assert "     Other text." in text
    assert text.endswith("  notes: (empty)")
    assert "q-0001" not in text
    assert every_file(workspace) == before


def test_a_review_of_every_question_follows_the_file_order(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    seed(fixture_corpus)
    write_chunks(fixture_corpus)

    text = review(fixture_corpus, None)

    headers = [line.split()[0] for line in text.splitlines() if "  type: " in line]
    assert headers == [f"q-{n:04d}" for n in range(1, 51)]


def test_a_review_of_an_unknown_question_names_the_known_ids(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    seed(fixture_corpus)
    write_chunks(fixture_corpus)

    with pytest.raises(
        SeedReviewError, match="q-0099 is not a seed question; .* q-0001 to q-0050"
    ):
        review(fixture_corpus, "q-0099")


def test_a_review_without_the_chunks_file_says_how_to_make_it(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    seed(fixture_corpus)
    path = write_chunks(fixture_corpus)
    path.unlink()

    with pytest.raises(SeedReviewError, match=f"{path} is missing; .*hangar chunk"):
        review(fixture_corpus, "q-0001")


def test_a_review_with_chunks_the_run_did_not_retrieve_says_they_changed(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    seed(fixture_corpus)
    path = write_chunks(fixture_corpus)
    path.write_text(CHUNKS[0].model_dump_json())

    with pytest.raises(SeedReviewError, match=f"{path} has no chunk {CHUNKS[1].id}"):
        review(fixture_corpus, "q-0001")


def test_a_review_without_seed_results_names_the_missing_file(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    answers = workspace / "results" / "v0" / "seed-run.jsonl"

    with pytest.raises(SeedResultsMissingError, match=f"{answers} is missing"):
        review(fixture_corpus, "q-0001")


def test_a_review_of_a_question_without_an_answer_record_names_the_file(
    fixture_corpus: FixtureCorpus, workspace: Path
) -> None:
    results = seed(fixture_corpus)
    write_chunks(fixture_corpus)
    answers = results / "seed-run.jsonl"
    answers.write_text(answers.read_text().splitlines()[0])

    with pytest.raises(SeedReviewError, match=f"{answers} has no answer for q-0002"):
        review(fixture_corpus, "q-0002")
