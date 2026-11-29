import datetime
from pathlib import Path

import pytest

from hangar.core.config import PipelineConfig
from hangar.core.records import run_totals
from hangar.evaluation.release_card import (
    ReleaseCardError,
    release_card,
    results_table,
)
from hangar.pipelines.config import load_pipeline_config
from hangar.pipelines.release import (
    RESULTS_END,
    RESULTS_START,
    replace_results,
    run_release_card,
)
from tests.builders import run_record, seed_answers, seed_summary
from tests.fixture_corpus import ROOT

RELEASE_DATE = datetime.date(2026, 12, 10)
VERSION = "0.0.0"
SUMMARY = seed_summary()
RUN = run_record(release=True, totals=run_totals(seed_answers()))
README = (
    f"# Title\n\n## Results\n\n{RESULTS_START}\n\nPlaceholder.\n\n{RESULTS_END}\n\n"
    "End.\n"
)


def config() -> PipelineConfig:
    return load_pipeline_config(ROOT / "configs" / "pipelines" / "v0.yaml")


@pytest.fixture
def results(tmp_path: Path) -> Path:
    """A results folder holding the fixture seed summary and release run."""
    folder = tmp_path / "results" / "v0"
    folder.mkdir(parents=True)
    (folder / "summary.json").write_text(SUMMARY.model_dump_json(indent=2))
    (folder / "run.json").write_text(RUN.model_dump_json(indent=2))

    return folder


def card(results: Path, readme: Path | None = None) -> str:
    return run_release_card(
        config(),
        RELEASE_DATE,
        VERSION,
        readme=readme,
        results_dir=results.parent,
    )


def test_the_card_is_rendered_from_the_results_folder_of_the_run(
    results: Path,
) -> None:
    expected = release_card(SUMMARY, RUN, version=VERSION, release_date=RELEASE_DATE)

    assert card(results) == expected


@pytest.mark.parametrize(
    ("missing", "hint"),
    [("summary.json", "hangar seed summarize"), ("run.json", "hangar seed run")],
)
def test_a_missing_results_file_is_named_with_the_command_that_writes_it(
    results: Path, missing: str, hint: str
) -> None:
    (results / missing).unlink()

    with pytest.raises(ReleaseCardError, match=f"{results / missing} is missing"):
        card(results)

    with pytest.raises(ReleaseCardError, match=hint):
        card(results)


def test_an_incomplete_summary_is_refused_with_its_file_and_field(
    results: Path,
) -> None:
    summary = results / "summary.json"
    summary.write_text(SUMMARY.model_dump_json(exclude={"scores"}))

    with pytest.raises(ReleaseCardError, match=f"{summary}: scores: Field required"):
        card(results)


def test_a_file_that_is_not_json_is_refused_with_its_name(results: Path) -> None:
    run = results / "run.json"
    run.write_text("not json")

    with pytest.raises(ReleaseCardError, match=f"{run}: "):
        card(results)


def test_the_readme_table_is_rewritten_between_the_markers(
    results: Path, tmp_path: Path
) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(README)

    card(results, readme)

    table = results_table(SUMMARY, version=VERSION)
    assert readme.read_text() == (
        f"# Title\n\n## Results\n\n{RESULTS_START}\n\n{table}\n{RESULTS_END}\n\nEnd.\n"
    )


def test_rewriting_the_readme_again_leaves_it_unchanged(
    results: Path, tmp_path: Path
) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(README)

    card(results, readme)
    first = readme.read_text()
    card(results, readme)

    assert readme.read_text() == first


def test_a_readme_without_its_markers_is_refused_and_left_unchanged(
    results: Path, tmp_path: Path
) -> None:
    readme = tmp_path / "README.md"
    readme.write_text("# Title\n")

    with pytest.raises(ReleaseCardError, match=f"{readme} needs one"):
        card(results, readme)

    assert readme.read_text() == "# Title\n"


@pytest.mark.parametrize(
    "text",
    [
        f"{RESULTS_END}\n{RESULTS_START}\n",
        f"{RESULTS_START}\n{RESULTS_START}\n{RESULTS_END}\n",
        f"{RESULTS_START}\n",
    ],
)
def test_markers_out_of_order_twice_or_alone_are_refused(text: str) -> None:
    with pytest.raises(ReleaseCardError, match="needs one"):
        replace_results(text, "table\n", Path("README.md"))


def test_the_projects_readme_has_its_results_markers() -> None:
    readme = ROOT / "README.md"

    replace_results(readme.read_text(), "table\n", readme)
