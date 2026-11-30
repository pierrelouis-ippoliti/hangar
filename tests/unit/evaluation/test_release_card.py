import datetime

import pytest

from hangar.core.provenance import Hardware
from hangar.core.records import RunRecord, run_totals
from hangar.evaluation.release_card import (
    ReleaseCardError,
    release_card,
    results_table,
)
from tests.builders import run_record, seed_answers, seed_summary

RELEASE_DATE = datetime.date(2026, 12, 10)


def release_run(**changes: object) -> RunRecord:
    fields: dict[str, object] = {
        "release": True,
        "totals": run_totals(seed_answers()),
    }
    fields.update(changes)

    return run_record(**fields)


def card() -> str:
    return release_card(
        seed_summary(), release_run(), version="0.0.0", release_date=RELEASE_DATE
    )


def test_the_card_gives_the_facts_of_the_release_from_its_files() -> None:
    run = release_run()
    summary = seed_summary()
    lines = card().splitlines()

    assert run.code is not None

    assert lines[0] == "## Release card"
    assert "| Version | 0.0.0 |" in lines
    assert "| Date | 2026-12-10 |" in lines
    assert "| Git tag | `v0.0.0` |" in lines
    assert f"| Commit | `{run.code.commit[:12]}` |" in lines
    assert "| Corpus snapshot | c1 |" in lines
    assert (
        f"| Evaluation set | seed set s1, {summary.scores.questions} questions, "
        f"SHA-256 `{summary.questions_sha256[:12]}` |"
    ) in lines
    assert f"| Configuration hash | `{run.config_hash[:12]}` |" in lines
    assert "| Embedding model | `BAAI/bge-m3` at `5617a9f61b02` |" in lines
    assert "| Language model | `mistral-small-2603` |" in lines


CHUNK_VECTORS = "the chunk vectors' hardware is not recorded"


@pytest.mark.parametrize(
    ("hardware", "value"),
    [
        (
            Hardware(device="cuda:0", gpu="NVIDIA T600 Laptop GPU"),
            f"Questions embedded on `cuda:0` (NVIDIA T600 Laptop GPU); {CHUNK_VECTORS}",
        ),
        (
            Hardware(device="cpu", gpu=None),
            f"Questions embedded on `cpu`; {CHUNK_VECTORS}",
        ),
        (None, f"Not recorded for the questions; {CHUNK_VECTORS}"),
    ],
)
def test_the_card_says_where_the_seed_run_embedded_the_questions(
    hardware: Hardware | None, value: str
) -> None:
    rendered = release_card(
        seed_summary(),
        release_run(embedding_hardware=hardware),
        version="0.0.0",
        release_date=RELEASE_DATE,
    )

    assert f"| Hardware | {value} |" in rendered.splitlines()


def test_the_card_gives_the_seed_runs_totals() -> None:
    totals = release_run().totals
    lines = card().splitlines()

    assert f"| Seed run | `{release_run().run_id}`, {totals.answers} answers |" in lines
    assert (
        f"| Tokens | {totals.input_tokens:,} in, {totals.output_tokens:,} out |"
    ) in lines
    assert (
        f"| Cost | ${totals.cost.free_tier_usd:.4f} on the free tier, "
        f"${totals.cost.list_price_usd:.4f} at list price |"
    ) in lines
    assert (
        f"| Time | {totals.retrieval_seconds:.1f} s retrieving, "
        f"{totals.generation_seconds:.1f} s generating |"
    ) in lines


def test_the_card_lists_every_count_of_the_summary() -> None:
    scores = seed_summary().scores
    lines = card().splitlines()
    rows = {
        "Retrieval": scores.retrieval,
        "Correctness": scores.correctness,
        "Citations": scores.citations,
        "Behaviour": scores.behaviour,
        "Failure cause": scores.causes,
    }

    assert "### Seed set results" in lines
    assert f"| Questions | {scores.questions} |" in lines

    for name, counts in rows.items():
        listed = ", ".join(f"{value}: {count}" for value, count in counts.items())

        assert f"| {name} | {listed} |" in lines


def test_the_card_names_the_answers_without_a_valid_citation() -> None:
    gap = seed_summary().scores.answers_without_valid_citation

    assert gap.count > 0
    assert (
        f"| Answers without a valid citation | {gap.count} "
        f"({', '.join(gap.question_ids)}) |"
    ) in card().splitlines()


def test_the_card_holds_no_question_or_answer_text() -> None:
    rendered = card()

    for answer in seed_answers():
        assert answer.question not in rendered
        assert answer.completion.text not in rendered


def test_the_same_files_give_the_same_card() -> None:
    assert card() == card()


def test_a_run_that_is_not_a_release_run_is_refused() -> None:
    with pytest.raises(ReleaseCardError, match="not a release run"):
        release_card(
            seed_summary(),
            release_run(release=False),
            version="0.0.0",
            release_date=RELEASE_DATE,
        )


def test_a_summary_and_a_run_of_different_configurations_are_refused() -> None:
    summary = seed_summary(config_hash="f" * 64)

    with pytest.raises(ReleaseCardError, match="different configurations"):
        release_card(summary, release_run(), version="0.0.0", release_date=RELEASE_DATE)


def test_a_summary_and_a_run_of_different_seed_sets_are_refused() -> None:
    summary = seed_summary(seed_set="s2")

    with pytest.raises(ReleaseCardError, match="different seed sets: s2 and s1"):
        release_card(summary, release_run(), version="0.0.0", release_date=RELEASE_DATE)


def test_a_run_that_answered_no_seed_set_is_refused() -> None:
    with pytest.raises(ReleaseCardError, match="different seed sets: s1 and none"):
        release_card(
            seed_summary(),
            release_run(seed_set=None),
            version="0.0.0",
            release_date=RELEASE_DATE,
        )


def test_the_results_table_gives_the_tag_and_the_cards_score_rows() -> None:
    table = results_table(seed_summary(), version="0.0.0")
    score_rows = card().split("### Seed set results\n\n")[1]

    assert table == f"Seed set results of `v0.0.0`, scored by hand:\n\n{score_rows}"
