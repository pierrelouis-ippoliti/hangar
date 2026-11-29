"""
The seed run, every seed question answered, and the summary of its scores.

The run's records go to a new folder of their own, ``<data folder>/runs/<run
ID>/``, like those of ``hangar ask --record``. Once every question is
answered, its three files are copied to ``results/<run name>/``, the
committed results, where they replace those of the previous seed run:

- ``seed-run.jsonl``: one answer record per question, in file order.
- ``run.json``: the run record.
- ``scoring.csv``: the scoring sheet, to score by hand.

Once the sheet is scored, ``summarize_seed`` writes ``summary.json`` next to
it, with the counts of its scores.
"""

import logging
import shutil
from pathlib import Path

from hangar.core.config import PipelineConfig, config_hash
from hangar.core.errors import HangarError
from hangar.core.records import AnswerRecord
from hangar.core.retrieval import ScoredChunk
from hangar.corpus.manifest import load_snapshot
from hangar.evaluation.scoring import hand_scored_rows, scoring_sheet
from hangar.evaluation.seed import load_seed_questions
from hangar.evaluation.summary import SeedSummary, summarize_scores
from hangar.files import file_sha256, write_text
from hangar.generation.llm import LlmClient
from hangar.generation.prompt import load_prompt_template
from hangar.observability.recorder import RUN_FILE, FileRunRecorder
from hangar.pipelines.answer import AnswerPipeline
from hangar.pipelines.ask import PROMPTS_DIR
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


class ScoresWouldBeLostError(HangarError):
    """A published scoring sheet with hand scores, which a new run must not replace."""


class SeedResultsMissingError(HangarError):
    """A summary asked for before a seed run published its results."""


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
    Answer every seed question, then publish the records and the scoring sheet.

    The quick checks come first: the API key, the manifest, the seed
    questions, the prompt file and, for a release run, the checkout. Only
    then is the embedding model loaded and the language model called. A run
    that stops halfway keeps its answers in its run folder, and publishes
    nothing.

    Args:
        settings: Where Hangar runs: the data folder, the Qdrant server,
            the device and the Mistral API key.
        config: The pipeline configuration.
        run_id: The run's ID, shared with its log file.
        release: Whether the run produces release results, which must come
            from a clean commit.
        questions_path: The seed questions file.
        results_dir: The folder of committed results. The files go to
            ``<results_dir>/<run name>/``.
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
        ScoresWouldBeLostError: If the published scoring sheet holds hand
            scores. Nothing is published then.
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
    run = AnsweringRun(run_id, config, recorder, code, release=release)
    logger.info("recording the answers in %s", run_folder)

    keeper = TextKeepingRetriever(retriever or configured_retriever(settings, config))
    pipeline = AnswerPipeline(keeper, template, documents, llm, config)
    retrieved = {}

    for number, question in enumerate(questions, start=1):
        logger.info("answering %s (%d of %d)", question.id, number, len(questions))
        run.record_answer(pipeline.answer(question.question, run_id, question.id))
        retrieved[question.id] = keeper.texts[question.question]

    run.finish()
    sheet = scoring_sheet(questions, retrieved)
    (run_folder / SCORING_FILE).write_text(sheet, encoding="utf-8")

    results_folder = results_dir / config.run.name
    _refuse_to_replace_hand_scores(results_folder / SCORING_FILE, sheet)
    _publish(run_folder, results_folder)


class TextKeepingRetriever:
    """
    Passes each question to another retriever, keeping the text it found.

    Answer records keep no chunk text, but the retrieval proposal of the
    scoring sheet searches the text of the chunks each question got.

    Attributes:
        id: The ID of the retriever it passes questions to.
        texts: The text of each chunk found, best first, keyed by question.
    """

    def __init__(self, retriever: Retriever) -> None:
        """
        Set up the retriever.

        Args:
            retriever: The retriever that finds the chunks.
        """
        self.id = retriever.id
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


def _refuse_to_replace_hand_scores(published: Path, sheet: str) -> None:
    if not published.is_file():
        return

    scored = hand_scored_rows(published.read_text(encoding="utf-8"), sheet)

    if scored:
        raise ScoresWouldBeLostError(
            f"{published} holds hand scores for {', '.join(scored)}; commit or "
            "move it before rerunning the seed run. Nothing was published; this "
            "run's files are in its run folder"
        )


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
    sheet is not completely scored.

    Args:
        config: The pipeline configuration.
        questions_path: The seed questions file.
        results_dir: The folder of committed results.

    Raises:
        SeedResultsMissingError: If the sheet or the answer records are
            missing.
        ConfigError: If the manifest can't be read.
        SeedQuestionsError: If the seed questions file is missing or is not
            a complete, valid seed set.
        IncompleteScoresError: If the sheet lacks a row or a score, or holds
            a value off the rubric.
    """
    results_folder = results_dir / config.run.name
    sheet = results_folder / SCORING_FILE
    answers_path = results_folder / ANSWERS_FILE

    for path in (sheet, answers_path):
        if not path.is_file():
            raise SeedResultsMissingError(
                f"{path} is missing; run hangar seed run first"
            )

    corpus = config.corpus
    documents = load_snapshot(corpus.manifest, corpus.snapshot)
    questions = load_seed_questions(questions_path, [d.id for d in documents])
    answers = _read_answers(answers_path)
    scores = summarize_scores(sheet, questions, answers)

    summary = SeedSummary(
        config_hash=config_hash(config),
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


def _read_answers(path: Path) -> list[AnswerRecord]:
    lines = path.read_text(encoding="utf-8").splitlines()

    return [AnswerRecord.model_validate_json(line) for line in lines if line]
