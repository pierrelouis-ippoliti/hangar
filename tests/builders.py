"""
Builders for the domain objects that more than one test module needs.

Each builder fills in valid defaults, so a test names only the fields it
cares about.
"""

import datetime
import json
from pathlib import Path
from typing import Any

from hangar.core.chunks import Chunk, PassageRef, chunk_id
from hangar.core.citations import Citation
from hangar.core.completions import Completion
from hangar.core.corpus import DocumentSpec
from hangar.core.costs import Cost
from hangar.core.parsed import PageLocation, SectionLocation
from hangar.core.provenance import CodeVersion, Hardware
from hangar.core.questions import read_questions
from hangar.core.records import (
    AnswerRecord,
    ModelVersions,
    RunRecord,
    ScoredChunkRef,
    StageTimings,
    run_totals,
)
from hangar.core.retrieval import ScoredChunk
from hangar.evaluation.summary import SeedSummary, summarize_scores
from hangar.files import file_sha256

DOCUMENT_ID = "example-handbook"
CHUNKER_ID = "fixed512"
RUN_ID = "20261125T120000Z-1a2b3c4d"
STARTED_AT = datetime.datetime(2026, 11, 25, 12, 0, 0, tzinfo=datetime.UTC)

# Four made-up seed questions, their answer records and a scored sheet.
SEED_FIXTURES = Path(__file__).parent / "fixtures" / "seed"


def page(
    index: int = 1, label: str | None = None, *, document_id: str = DOCUMENT_ID
) -> PassageRef:
    """
    A reference to one page of a PDF document.
    """
    return PassageRef(
        id=f"{document_id}#p{index}",
        location=PageLocation(page_index=index, page_label=label),
    )


def section(
    label: str | None,
    *,
    document_id: str = "tc-std-571",
    heading_path: tuple[str, ...] = ("Standard 571",),
) -> PassageRef:
    """
    A reference to one section, or to the front matter when the label is None.
    """
    passage_id = f"{document_id}#s{label}" if label else f"{document_id}#front"

    return PassageRef(
        id=passage_id,
        location=SectionLocation(label=label, heading_path=heading_path),
    )


def chunk(
    text: str = "torque the bolt",
    *,
    start: int = 0,
    document_id: str | None = None,
    passages: list[PassageRef] | None = None,
) -> Chunk:
    """
    A chunk of the given text, with its ID computed from its offsets.

    Args:
        text: The chunk's text. Its token count is its number of words.
        start: The offset of its first character in the canonical text.
        document_id: The document it comes from. By default, the document of
            its first passage, or ``example-handbook`` without passages.
        passages: The passages it covers. By default, page 1 of the document.

    Returns:
        The chunk, made by the fixed512 chunker.
    """
    if passages is None:
        passages = [page(document_id=document_id or DOCUMENT_ID)]

    if document_id is None:
        document_id = passages[0].id.split("#")[0]

    end = start + len(text)

    return Chunk(
        id=chunk_id(document_id, CHUNKER_ID, start, end),
        document_id=document_id,
        chunker_id=CHUNKER_ID,
        start=start,
        end=end,
        text=text,
        token_count=len(text.split()),
        passages=passages,
    )


def consecutive_chunks(
    texts: list[str], *, document_id: str = DOCUMENT_ID
) -> list[Chunk]:
    """
    Chunks that follow one another from offset 0, one per text.
    """
    chunks, start = [], 0

    for text in texts:
        chunks.append(chunk(text, start=start, document_id=document_id))
        start += len(text)

    return chunks


def scored(
    scored_chunk: Chunk | None = None,
    *,
    score: float = 0.71,
    rank: int = 1,
    retriever_id: str = "dense",
) -> ScoredChunk:
    """
    A retrieval result for the given chunk, or for the default chunk.
    """
    return ScoredChunk(
        chunk=scored_chunk or chunk(),
        score=score,
        rank=rank,
        retriever_id=retriever_id,
    )


def document_spec(**changes: Any) -> DocumentSpec:
    """
    The manifest entry of an FAA handbook, with the given fields changed.

    Args:
        **changes: Field values that replace the defaults, such as
            ``id="tc-std-571"`` or ``format="html"``.

    Returns:
        The validated document spec.
    """
    fields: dict[str, Any] = {
        "id": "faa-h-8083-30b",
        "title": "Aviation Maintenance Technician Handbook – General",
        "authority": "FAA",
        "type": "handbook",
        "language": "en",
        "source_url": "https://example.org/handbook.pdf",
        "official_url": "https://example.org/handbook.pdf",
        "format": "pdf",
        "edition": "B",
        "content_date": datetime.date(2023, 7, 21),
        "page_modified_date": datetime.date(2023, 7, 27),
        "retrieved_on": datetime.date(2026, 11, 4),
        "status": "active",
        "sha256": "0123456789abcdef" * 4,
        "reuse_note": "Made up for tests.",
    }
    fields.update(changes)

    return DocumentSpec.model_validate(fields)


def completion(
    *, input_tokens: int = 900, output_tokens: int = 100, latency_seconds: float = 1.5
) -> Completion:
    """
    A finished completion that cites source [1].
    """
    return Completion(
        text="Torque the bolt to 25 inch-pounds [1].",
        model_id="mistral-small-2603",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_seconds=latency_seconds,
        finish_reason="stop",
    )


def citation(cited: Chunk, marker: int = 1) -> Citation:
    """
    A valid citation of the given chunk.
    """
    return Citation(
        marker=marker,
        valid=True,
        chunk_id=cited.id,
        document_id=cited.document_id,
        passages=cited.passages,
    )


def answer_record(**changes: Any) -> AnswerRecord:
    """
    The record of an answer that cites its one retrieved chunk.

    Args:
        **changes: Field values that replace the defaults, such as
            ``question_id="q-0001"`` or ``completion=completion(...)``.

    Returns:
        The validated answer record.
    """
    retrieved = chunk()
    fields: dict[str, Any] = {
        "run_id": RUN_ID,
        "question_id": None,
        "question": "How tight should the bolt be?",
        "scored_chunks": (ScoredChunkRef.of(scored(retrieved)),),
        "prompt_version": "answer-v0",
        "completion": completion(),
        "citations": (citation(retrieved),),
        "timings": StageTimings(retrieval_seconds=0.25, generation_seconds=1.75),
        "cost": Cost(free_tier_usd=0.0, list_price_usd=0.000195),
    }
    fields.update(changes)

    return AnswerRecord.model_validate(fields)


def run_record(**changes: Any) -> RunRecord:
    """
    The record of a clean 90-second run with one answer.

    Args:
        **changes: Field values that replace the defaults, such as
            ``code=None``.

    Returns:
        The validated run record.
    """
    fields: dict[str, Any] = {
        "run_id": RUN_ID,
        "config_hash": "1a2b3c4d" + "0" * 56,
        "code": CodeVersion(commit="0123456789" * 4, dirty=False),
        "release": False,
        "snapshot": "c1",
        "seed_set": "s1",
        "models": ModelVersions(
            embedding_model="BAAI/bge-m3",
            embedding_revision="5617a9f61b028005a4858fdac845db406aefb181",
            generation_model="mistral-small-2603",
        ),
        "embedding_hardware": Hardware(device="cuda:0", gpu="NVIDIA T600 Laptop GPU"),
        "started_at": STARTED_AT,
        "ended_at": STARTED_AT + datetime.timedelta(seconds=90),
        "totals": run_totals([answer_record()]),
    }
    fields.update(changes)

    return RunRecord.model_validate(fields)


# Seed question records, as the plain fields of a JSON line. Every one is
# made up: the seed questions are written by hand.


def evidence_fields(**changes: Any) -> dict[str, Any]:
    """
    The fields of a grade-2 evidence item, with the given fields changed.
    """
    item: dict[str, Any] = {
        "document_id": "example-handbook",
        "location": "p2",
        "quote": "An example sentence.",
        "grade": 2,
    }
    item.update(changes)

    return item


def question_fields(**changes: Any) -> dict[str, Any]:
    """
    The fields of a valid lookup question, with the given fields changed.

    Args:
        **changes: Field values that replace the defaults, such as
            ``id="q-0002"`` or ``evidence=[]``.

    Returns:
        The fields, ready to write as a line of a questions file.
    """
    fields: dict[str, Any] = {
        "id": "q-0001",
        "question": "Example question?",
        "type": "lookup",
        "authority": "FAA",
        "expected": "answer",
        "evidence": [evidence_fields()],
        "reference_answer": ["Example key fact."],
        "origin": "human",
        "author": "Example Author",
        "created": "2026-11-27",
        "notes": "",
    }
    fields.update(changes)

    return fields


def jsonl(*records: dict[str, Any]) -> str:
    """
    The text of a JSON lines file holding the given records.
    """
    return "\n".join(json.dumps(r) for r in records) + "\n"


def seed_set_fields() -> list[dict[str, Any]]:
    """
    The fields of a complete seed set: 50 questions in the target mix.

    Returns:
        The records ``q-0001`` to ``q-0050``. The five unanswerable ones,
        at the end, expect ``abstain`` and have no evidence.
    """
    kinds = (
        [("lookup", "FAA")] * 8
        + [("table", "FAA")] * 8
        + [("procedure", "FAA")] * 7
        + [("explanation", "FAA")] * 5
        + [("regulatory", "TC")] * 8
        + [("identifier", "TC")] * 5
        + [("multi-part", "FAA")] * 2
        + [("multi-part", "TC")] * 2
        + [("unanswerable", "none")] * 5
    )
    records = []

    for n, (kind, authority) in enumerate(kinds, start=1):
        changes: dict[str, Any] = {"type": kind, "authority": authority}

        if kind == "unanswerable":
            changes.update(expected="abstain", evidence=[])

        records.append(question_fields(id=f"q-{n:04d}", **changes))

    return records


def seed_answers() -> list[AnswerRecord]:
    """
    The answer records of the fixture seed run, in file order.
    """
    lines = (SEED_FIXTURES / "seed-run.jsonl").read_text().splitlines()

    return [AnswerRecord.model_validate_json(line) for line in lines]


def seed_summary(**changes: Any) -> SeedSummary:
    """
    The summary of the fixture seed run, counted from its scored sheet.

    The counts come from the fixture files, so no score is typed here. The
    configuration hash is that of ``run_record()``.

    Args:
        **changes: Field values that replace the defaults, such as
            ``config_hash="..."``.

    Returns:
        The validated summary.
    """
    questions, problems = read_questions(
        (SEED_FIXTURES / "questions.jsonl").read_text()
    )
    assert problems == []

    sheet = SEED_FIXTURES / "scoring.csv"
    fields: dict[str, Any] = {
        "config_hash": run_record().config_hash,
        "seed_set": run_record().seed_set,
        "questions_sha256": file_sha256(SEED_FIXTURES / "questions.jsonl"),
        "answers_sha256": file_sha256(SEED_FIXTURES / "seed-run.jsonl"),
        "scoring_sha256": file_sha256(sheet),
        "scores": summarize_scores(sheet, questions, seed_answers()),
    }
    fields.update(changes)

    return SeedSummary.model_validate(fields)
