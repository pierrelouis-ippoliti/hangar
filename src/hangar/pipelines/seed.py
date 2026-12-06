"""
The seed run, every seed question answered, and the summary of its scores.

The run's records go to a new folder of their own, ``<data folder>/runs/<run
ID>/``, like those of ``hangar ask --record``:

- ``seed-run.jsonl``: one answer record per question, in file order.
- ``run.json``: the run record.
- ``scoring.csv``: the scoring sheet, to score by hand.

Once every question is answered, a release run copies the three files to
``results/<run name>/``, the committed results, where they replace those of
the previous seed run. When the published sheet is already scored by hand,
the published results stay as they are, and the run's files stay in its run
folder, so a rerun never loses the scores. A run without ``--release`` is a
trial, and its files stay in its run folder.

Once the sheet is scored, ``summarize_seed`` writes ``summary.json`` next to
it, with the counts of its scores. It refuses results whose ``run.json`` is
not that of a release run on a clean commit.

To score the sheet, ``review_seed`` reads the published answers back with
the text of their chunks, from the local chunks file. It writes nothing.
"""

import logging
import shutil
from pathlib import Path

from hangar.core.chunks import chunker_id
from hangar.core.config import PipelineConfig, config_hash
from hangar.core.errors import HangarError
from hangar.core.questions import QuestionRecord
from hangar.core.records import AnswerRecord, RunRecord
from hangar.core.retrieval import ScoredChunk
from hangar.corpus.manifest import load_snapshot
from hangar.evaluation.review import format_review
from hangar.evaluation.scoring import hand_scored_rows, scoring_rows, scoring_sheet
from hangar.evaluation.seed import load_seed_questions
from hangar.evaluation.summary import SeedSummary, summarize_scores
from hangar.files import file_sha256, write_text
from hangar.generation.llm import LlmClient
from hangar.generation.prompt import load_prompt_template
from hangar.observability.recorder import RUN_FILE, FileRunRecorder
from hangar.pipelines.answer import AnswerPipeline
from hangar.pipelines.ask import PROMPTS_DIR
from hangar.pipelines.chunk_file import read_chunks
from hangar.pipelines.provenance import code_version
from hangar.pipelines.registry import build_llm_client
from hangar.pipelines.runs import AnsweringRun, require_clean_commit
from hangar.pipelines.search import configured_retriever
from hangar.pipelines.settings import Settings
from hangar.retrieval.retriever import Retriever

SEED_QUESTIONS = Path("eval/seed/questions.jsonl")
ANSWERS_FILE = "seed-run.jsonl"
SCORING_FILE = "scoring.csv"
SUMMARY_FILE = "summary.json"

logger = logging.getLogger(__name__)


class SeedResultsMissingError(HangarError):
    """A summary asked for before a seed run published its results."""


class NotAReleaseRunError(HangarError):
    """Published seed results that don't come from a release run on a clean commit."""


class SeedReviewError(HangarError):
    """A seed answer that can't be reviewed: an unknown question, or missing chunks."""


def run_seed(
    settings: Settings,
    config: PipelineConfig,
    run_id: str,
    *,
    release: bool = False,
    questions_path: Path = SEED_QUESTIONS,
    results_dir: Path = Path("results"),
    retriever: Retriever | None = None,
    llm: LlmClient | None = None,
) -> None:
    """
    Answer every seed question, and write the records and the scoring sheet.

    The quick checks come first: the API key, the manifest, the seed
    questions, the prompt file and, for a release run, the checkout. Only
    then is the embedding model loaded and the language model called. Only
    a release run that answers every question publishes its files to
    ``results/``, and only while the published sheet holds no hand scores.
    Any other run keeps them in its run folder, and says where.

    Args:
        settings: Where Hangar runs: the data folder, the Qdrant server,
            the device and the Mistral API key.
        config: The pipeline configuration.
        run_id: The run's ID, shared with its log file.
        release: Whether the run produces release results, which must come
            from a clean commit and are the only ones published.
        questions_path: The seed questions file.
        results_dir: The folder of committed results. A release run's files
            go to ``<results_dir>/<run name>/``.
        retriever: The retriever to use instead of the configured one, for
            tests.
        llm: The language model client to use instead of the configured
            one, for tests.

    Raises:
        ConfigError: If the API key is not set, or the manifest can't be
            read.
        SeedQuestionsError: If the seed questions file is missing or is not
            a complete, valid seed set.
        PromptError: If the prompt file is broken.
        RunFolderExistsError: If the run's folder already exists.
        ReleaseError: If ``release`` is true and the checkout is not a
            clean commit.
        VectorIndexError: If Qdrant or the collection can't be used.
        LlmError: If the language model gives no completion.
    """
    if llm is None:
        llm = build_llm_client(config.generation, settings.mistral_api_key)

    corpus = config.corpus
    documents = {d.id: d for d in load_snapshot(corpus.manifest, corpus.snapshot)}
    questions = load_seed_questions(questions_path, documents.keys())
    logger.info("read %s: %d questions", questions_path, len(questions))
    template = load_prompt_template(PROMPTS_DIR, config.generation.prompt)

    code = code_version(Path.cwd())

    # Before the run folder exists, so a refused release run leaves nothing.
    if release:
        require_clean_commit(code)

    run_folder = settings.data_dir / "runs" / run_id
    recorder = FileRunRecorder(run_folder, ANSWERS_FILE)
    run = AnsweringRun(
        run_id,
        config,
        recorder,
        code,
        release=release,
        seed_set=config.evaluation.seed_set,
    )
    logger.info("recording the answers in %s", run_folder)

    keeper = TextKeepingRetriever(retriever or configured_retriever(settings, config))
    pipeline = AnswerPipeline(keeper, template, documents, llm, config)
    retrieved = {}

    for number, question in enumerate(questions, start=1):
        logger.info("answering %s (%d of %d)", question.id, number, len(questions))
        run.record_answer(pipeline.answer(question.question, run_id, question.id))
        retrieved[question.id] = keeper.texts[question.question]

    run.finish(keeper.embedding_hardware)
    sheet = scoring_sheet(questions, retrieved)
    (run_folder / SCORING_FILE).write_text(sheet, encoding="utf-8")
    results_folder = results_dir / config.run.name

    if not release:
        logger.info(
            "this is not a release run, so its files stay in %s; only "
            "hangar seed run --release publishes them to %s",
            run_folder,
            results_folder,
        )

        return

    published_sheet = results_folder / SCORING_FILE
    scored = _hand_scored_rows(published_sheet, sheet)

    if scored:
        logger.warning(
            "%s is scored by hand (%d of %d rows), so the published results in "
            "%s were kept and this run was not published; its files are in %s. "
            "To replace the published results, move the scored sheet out of %s "
            "first",
            published_sheet,
            len(scored),
            len(questions),
            results_folder,
            run_folder,
            results_folder,
        )

        return

    _publish(run_folder, results_folder)


class TextKeepingRetriever:
    """
    Passes each question to another retriever, keeping the text it found.

    Answer records keep no chunk text, but the retrieval proposal of the
    scoring sheet searches the text of the chunks each question got.

    Attributes:
        id: The ID of the retriever it passes questions to.
        embedding_hardware: Where that retriever's embedding model runs.
        texts: The text of each chunk found, best first, keyed by question.
    """

    def __init__(self, retriever: Retriever) -> None:
        """
        Set up the retriever.

        Args:
            retriever: The retriever that finds the chunks.
        """
        self.id = retriever.id
        self.embedding_hardware = retriever.embedding_hardware
        self.texts: dict[str, list[str]] = {}
        self._retriever = retriever

    def retrieve(self, question: str) -> list[ScoredChunk]:
        """
        Find the chunks for a question, and keep their text.

        Args:
            question: The question, in plain words.

        Returns:
            The chunks the other retriever found.
        """
        results = self._retriever.retrieve(question)
        self.texts[question] = [result.chunk.text for result in results]

        return results


def _hand_scored_rows(published: Path, sheet: str) -> list[str]:
    if not published.is_file():
        return []

    return hand_scored_rows(published.read_text(encoding="utf-8"), sheet)


def _publish(run_folder: Path, results_folder: Path) -> None:
    results_folder.mkdir(parents=True, exist_ok=True)

    for name in (ANSWERS_FILE, RUN_FILE, SCORING_FILE):
        shutil.copyfile(run_folder / name, results_folder / name)

    logger.info(
        "wrote %s, %s and %s to %s",
        ANSWERS_FILE,
        RUN_FILE,
        SCORING_FILE,
        results_folder,
    )


def summarize_seed(
    config: PipelineConfig,
    *,
    questions_path: Path = SEED_QUESTIONS,
    results_dir: Path = Path("results"),
) -> None:
    """
    Write the summary of the scored sheet of the published seed run.

    The summary goes to ``<results_dir>/<run name>/summary.json``, next to
    the sheet and the answer records it counts. Nothing is written when the
    sheet is not completely scored, or when ``run.json`` is not that of a
    release run on a clean commit.

    Args:
        config: The pipeline configuration.
        questions_path: The seed questions file.
        results_dir: The folder of committed results.

    Raises:
        SeedResultsMissingError: If the sheet, the answer records or the
            run record are missing.
        NotAReleaseRunError: If the run record is not that of a release
            run, or has no commit or a dirty one.
        ConfigError: If the manifest can't be read.
        SeedQuestionsError: If the seed questions file is missing or is not
            a complete, valid seed set.
        IncompleteScoresError: If the sheet lacks a row or a score, or holds
            a value off the rubric.
    """
    results_folder = results_dir / config.run.name
    sheet = results_folder / SCORING_FILE
    answers_path = results_folder / ANSWERS_FILE
    run_path = results_folder / RUN_FILE

    for path in (sheet, answers_path, run_path):
        if not path.is_file():
            raise SeedResultsMissingError(
                f"{path} is missing; run hangar seed run --release first"
            )

    _require_release_run(run_path)

    corpus = config.corpus
    documents = load_snapshot(corpus.manifest, corpus.snapshot)
    questions = load_seed_questions(questions_path, [d.id for d in documents])
    answers = _read_answers(answers_path)
    scores = summarize_scores(sheet, questions, answers)

    summary = SeedSummary(
        config_hash=config_hash(config),
        seed_set=config.evaluation.seed_set,
        questions_sha256=file_sha256(questions_path),
        answers_sha256=file_sha256(answers_path),
        scoring_sha256=file_sha256(sheet),
        scores=scores,
    )
    summary_path = results_folder / SUMMARY_FILE
    write_text(summary_path, summary.model_dump_json(indent=2))
    logger.info(
        "wrote %s: %d questions, %d answers without a valid citation",
        summary_path,
        scores.questions,
        scores.answers_without_valid_citation.count,
    )


def _require_release_run(run_path: Path) -> None:
    run = RunRecord.model_validate_json(run_path.read_text(encoding="utf-8"))

    if not run.release:
        problem = "which was not a release run"
    elif run.code is None:
        problem = "which has no known commit"
    elif run.code.dirty:
        problem = f"which ran from a dirty checkout of commit {run.code.commit}"
    else:
        return

    raise NotAReleaseRunError(
        f"{run_path} is the record of run {run.run_id}, {problem}; only the "
        "results of hangar seed run --release, from a clean commit, are summarized"
    )


def _read_answers(path: Path) -> list[AnswerRecord]:
    lines = path.read_text(encoding="utf-8").splitlines()

    return [AnswerRecord.model_validate_json(line) for line in lines if line]


def review_seed(
    settings: Settings,
    config: PipelineConfig,
    question_id: str | None,
    *,
    questions_path: Path = SEED_QUESTIONS,
    results_dir: Path = Path("results"),
) -> str:
    """
    Read back the published seed answers, to score them by hand.

    Reads the seed questions, the published answer records and scoring
    sheet, and the text of the retrieved chunks from the local chunks file.
    It writes no file and calls no language model; the review is returned
    to be printed, since it holds chunk text (ADR-0003).

    Args:
        settings: Where Hangar runs. The chunks are read from
            ``<data folder>/chunks/<snapshot>/<chunker ID>/chunks.jsonl``.
        config: The pipeline configuration, which names the run, the
            snapshot and the chunker.
        question_id: The question to review, such as ``q-0001``, or None to
            review every question in file order.
        questions_path: The seed questions file.
        results_dir: The folder of committed results.

    Returns:
        The review of each question, as ``evaluation.review.format_review``
        writes it, joined by blank lines.

    Raises:
        SeedResultsMissingError: If the answer records or the scoring sheet
            are missing.
        SeedQuestionsError: If the seed questions file is missing or is not
            a complete, valid seed set.
        SeedReviewError: If the question is not a seed question, has no
            answer record, or the chunks file is missing or lacks one of
            its chunks.
    """
    results_folder = results_dir / config.run.name
    answers_path = results_folder / ANSWERS_FILE
    sheet = results_folder / SCORING_FILE

    for path in (answers_path, sheet):
        if not path.is_file():
            raise SeedResultsMissingError(
                f"{path} is missing; run hangar seed run --release first"
            )

    corpus = config.corpus
    documents = load_snapshot(corpus.manifest, corpus.snapshot)
    questions = load_seed_questions(questions_path, [d.id for d in documents])
    chosen = _chosen_questions(questions, question_id)
    answers = {a.question_id: a for a in _read_answers(answers_path)}
    rows = scoring_rows(sheet.read_text(encoding="utf-8"))
    chunks_path = (
        settings.data_dir
        / "chunks"
        / corpus.snapshot
        / chunker_id(config.chunking)
        / "chunks.jsonl"
    )
    texts = _chunk_texts(chunks_path)
    reviews = []

    for question in chosen:
        answer = answers.get(question.id)

        if answer is None:
            raise SeedReviewError(f"{answers_path} has no answer for {question.id}")

        for ref in answer.scored_chunks:
            if ref.chunk_id not in texts:
                raise SeedReviewError(
                    f"{chunks_path} has no chunk {ref.chunk_id}, retrieved for "
                    f"{question.id}; the chunks were rebuilt since the seed run, "
                    "so rebuild them from the seed run's commit"
                )

        reviews.append(format_review(question, answer, texts, rows.get(question.id)))

    return "\n\n".join(reviews)


def _chosen_questions(
    questions: list[QuestionRecord], question_id: str | None
) -> list[QuestionRecord]:
    if question_id is None:
        return questions

    chosen = [question for question in questions if question.id == question_id]

    if not chosen:
        raise SeedReviewError(
            f"{question_id} is not a seed question; the IDs run from "
            f"{questions[0].id} to {questions[-1].id}"
        )

    return chosen


def _chunk_texts(path: Path) -> dict[str, str]:
    if not path.is_file():
        raise SeedReviewError(
            f"{path} is missing; the chunk text is read from the local chunks "
            "file, so run hangar chunk first"
        )

    return {chunk.id: chunk.text for chunk in read_chunks(path)}
