import json
import re
import socket
from datetime import date
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pytest
import yaml

from hangar.cli import main
from hangar.core.config import config_hash
from hangar.core.records import run_totals
from hangar.evaluation.release_card import release_card, results_table
from hangar.pipelines.commands import run_command
from hangar.pipelines.config import load_pipeline_config
from tests.builders import run_record, seed_answers, seed_summary
from tests.fixture_corpus import FixtureCorpus

ROOT = Path(__file__).resolve().parents[2]
V0_CONFIG = ROOT / "configs" / "pipelines" / "v0.yaml"
SETTING_NAMES = [
    "MISTRAL_API_KEY",
    "HANGAR_DATA_DIR",
    "HANGAR_QDRANT_URL",
    "HF_HOME",
    "HANGAR_DEVICE",
    "HANGAR_LOG_LEVEL",
]
FAKE_KEY = "fake-mistral-key-0123456789"


@pytest.fixture(autouse=True)
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Run in an empty folder, with no .env file and no settings set."""
    for name in SETTING_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def run_logs(workspace: Path) -> list[Path]:
    # A run log is named after its run ID, such as 20261105T114319Z-1a2b3c4d.
    return list((workspace / "data" / "logs").glob("*T*Z-*.jsonl"))


def log_records(workspace: Path) -> list[dict[str, Any]]:
    (log_file,) = run_logs(workspace)
    return [json.loads(line) for line in log_file.read_text().splitlines()]


def unused_port_url() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"http://127.0.0.1:{port}/"


def test_version_flag_prints_the_installed_package_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])

    assert exit_info.value.code == 0
    assert capsys.readouterr().out == f"hangar {version('hangar')}\n"


def test_a_command_is_required() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main([])

    assert exit_info.value.code == 2


def test_seed_summarize_without_a_seed_run_names_the_missing_sheet(
    workspace: Path,
) -> None:
    assert main(["seed", "summarize", "--config", str(V0_CONFIG)]) == 1

    records = log_records(workspace)
    assert {r["stage"] for r in records} == {"seed summarize"}
    assert records[-1]["message"] == (
        "results/v0/scoring.csv is missing; run hangar seed run --release first"
    )


def test_release_card_without_a_summary_names_the_missing_file(
    workspace: Path,
) -> None:
    argv = ["release-card", "--date", "2026-12-10", "--config", str(V0_CONFIG)]

    assert main(argv) == 1

    records = log_records(workspace)
    assert {r["stage"] for r in records} == {"release-card"}
    assert records[-1]["message"] == (
        "results/v0/summary.json is missing; run hangar seed summarize first"
    )


def test_release_card_prints_the_card_and_rewrites_the_readme_table(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = seed_summary()
    run = run_record(release=True, totals=run_totals(seed_answers()))
    results = workspace / "results" / "v0"
    results.mkdir(parents=True)
    (results / "summary.json").write_text(summary.model_dump_json())
    (results / "run.json").write_text(run.model_dump_json())
    readme = workspace / "README.md"
    readme.write_text("<!-- results:start -->\n<!-- results:end -->\n")
    argv = ["release-card", "--date", "2026-12-10", "--readme", "README.md"]

    assert main([*argv, "--config", str(V0_CONFIG)]) == 0

    hangar_version = version("hangar")
    card = release_card(
        summary, run, version=hangar_version, release_date=date(2026, 12, 10)
    )
    assert capsys.readouterr().out == card
    assert results_table(summary, version=hangar_version) in readme.read_text()


def test_release_card_needs_a_date() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["release-card"])

    assert exit_info.value.code == 2


def test_a_command_with_invalid_arguments_is_refused_by_name(
    workspace: Path,
) -> None:
    # argparse always gives passage a document; run_command is called
    # directly to leave it out.
    assert run_command("passage", V0_CONFIG, document=None) == 1

    assert log_records(workspace)[-1]["message"] == (
        "hangar passage: the command or its arguments are invalid; see hangar --help"
    )


def test_config_defaults_to_the_v0_pipeline(workspace: Path) -> None:
    (workspace / "configs" / "pipelines").mkdir(parents=True)
    (workspace / "configs" / "pipelines" / "v0.yaml").write_text(V0_CONFIG.read_text())

    main(["parse"])

    assert any(
        r["message"].startswith("read configs/pipelines/v0.yaml")
        for r in log_records(workspace)
    )


def test_the_run_id_and_log_file_carry_the_start_time_and_config_hash(
    workspace: Path,
) -> None:
    short_hash = config_hash(load_pipeline_config(V0_CONFIG))[:8]

    main(["seed", "run", "--config", str(V0_CONFIG)])

    (log_file,) = run_logs(workspace)
    assert re.fullmatch(rf"\d{{8}}T\d{{6}}Z-{short_hash}", log_file.stem)
    assert {r["run_id"] for r in log_records(workspace)} == {log_file.stem}


def test_invalid_config_is_reported_before_logging_starts(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The run ID holds the config hash, so no run starts without a valid
    # config.
    config = workspace / "broken.yaml"
    config.write_text("corpus: {}\n")

    assert main(["doctor", "--config", str(config)]) == 1

    assert capsys.readouterr().err.startswith(f"hangar: {config}")
    assert run_logs(workspace) == []


def test_invalid_settings_are_reported_before_logging_starts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HANGAR_DEVICE", "tpu")

    assert main(["doctor", "--config", str(V0_CONFIG)]) == 1

    assert "HANGAR_DEVICE" in capsys.readouterr().err


def test_doctor_passes_when_every_check_passes(
    fake_qdrant: Any,
    monkeypatch: pytest.MonkeyPatch,
    workspace: Path,
) -> None:
    monkeypatch.setenv("HANGAR_QDRANT_URL", fake_qdrant.url)
    monkeypatch.setenv("MISTRAL_API_KEY", FAKE_KEY)

    assert main(["doctor", "--config", str(V0_CONFIG)]) == 0

    messages = [r["message"] for r in log_records(workspace)]
    for check in ("Python", "Qdrant", "API key", "Disk space", "Model cache"):
        assert any(m.startswith(f"pass  {check}:") for m in messages), check


def test_a_command_that_succeeds_logs_its_duration(
    fake_qdrant: Any,
    monkeypatch: pytest.MonkeyPatch,
    workspace: Path,
) -> None:
    monkeypatch.setenv("HANGAR_QDRANT_URL", fake_qdrant.url)
    monkeypatch.setenv("MISTRAL_API_KEY", FAKE_KEY)

    main(["doctor", "--config", str(V0_CONFIG)])

    last = log_records(workspace)[-1]
    assert re.fullmatch(r"hangar doctor finished in \d+\.\d s", last["message"])


def test_doctor_reports_every_check_and_fails_when_one_fails(
    monkeypatch: pytest.MonkeyPatch,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("HANGAR_QDRANT_URL", unused_port_url())
    monkeypatch.setenv("MISTRAL_API_KEY", FAKE_KEY)

    assert main(["doctor", "--config", str(V0_CONFIG)]) == 1

    screen = capsys.readouterr().err
    assert "fail  Qdrant:" in screen
    for check in ("Python", "API key", "Disk space", "Model cache"):
        assert f"pass  {check}:" in screen
    assert "1 of 5 checks failed: Qdrant" in screen


def test_api_key_never_reaches_the_screen_or_the_log_file(
    monkeypatch: pytest.MonkeyPatch,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("MISTRAL_API_KEY", FAKE_KEY)
    monkeypatch.setenv("HANGAR_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("HANGAR_QDRANT_URL", unused_port_url())

    main(["doctor", "--config", str(V0_CONFIG)])

    (log_file,) = run_logs(workspace)
    assert FAKE_KEY not in log_file.read_text()
    assert FAKE_KEY not in capsys.readouterr().err


def test_unexpected_error_is_logged_with_its_traceback_and_the_key_redacted(
    monkeypatch: pytest.MonkeyPatch,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def broken_checks(*args: object) -> None:
        raise RuntimeError(f"request failed with key {FAKE_KEY}")

    monkeypatch.setattr("hangar.pipelines.commands.run_checks", broken_checks)
    monkeypatch.setenv("MISTRAL_API_KEY", FAKE_KEY)

    assert main(["doctor", "--config", str(V0_CONFIG)]) == 1

    (last,) = log_records(workspace)[-1:]
    assert last["message"] == "hangar doctor stopped on an unexpected error"
    assert "RuntimeError: request failed with key [REDACTED]" in last["exception"]
    assert FAKE_KEY not in capsys.readouterr().err


def serve_corpus(
    fixture_corpus: FixtureCorpus,
    monkeypatch: pytest.MonkeyPatch,
    *,
    wrong_hash_for: str = "",
) -> Path:
    """Write the fixture corpus config, break one hash if asked; serve the files."""
    if wrong_hash_for:
        manifest = yaml.safe_load(fixture_corpus.manifest.read_text())

        for document in manifest["documents"]:
            if document["id"] == wrong_hash_for:
                document["sha256"] = "f" * 64

        fixture_corpus.manifest.write_text(yaml.safe_dump(manifest))

    monkeypatch.setattr(
        "hangar.pipelines.fetch.HttpDownloader",
        lambda user_agent: fixture_corpus.downloader,
    )

    return fixture_corpus.write_config()


def test_fetch_downloads_every_document_then_nothing_on_a_second_run(
    monkeypatch: pytest.MonkeyPatch, workspace: Path, fixture_corpus: FixtureCorpus
) -> None:
    config = serve_corpus(fixture_corpus, monkeypatch)
    downloader = fixture_corpus.downloader

    assert main(["fetch", "--config", str(config)]) == 0
    assert sorted(p.name for p in (workspace / "data" / "raw").iterdir()) == [
        "example-ac.html",
        "example-handbook.pdf",
        "example-regulation.xml",
    ]
    assert (workspace / "data" / "logs" / "fetch-log.jsonl").is_file()
    assert {r["document_id"] for r in log_records(workspace)} >= {
        d.id for d in fixture_corpus.documents
    }

    downloader.downloaded.clear()
    for log_file in run_logs(workspace):
        log_file.unlink()

    assert main(["fetch", "--config", str(config)]) == 0
    assert downloader.downloaded == []
    assert any(
        "0 downloaded, 3 already present" in r["message"]
        for r in log_records(workspace)
    )


def test_fetch_stops_on_a_hash_mismatch_with_an_error_naming_the_document(
    monkeypatch: pytest.MonkeyPatch, workspace: Path, fixture_corpus: FixtureCorpus
) -> None:
    config = serve_corpus(
        fixture_corpus, monkeypatch, wrong_hash_for="example-regulation"
    )

    assert main(["fetch", "--config", str(config)]) == 1

    last = log_records(workspace)[-1]
    assert last["level"] == "ERROR"
    assert last["message"].startswith("example-regulation: ")
    assert "SHA-256" in last["message"]


def test_parse_reads_the_snapshot_and_stops_on_a_missing_document(
    workspace: Path,
) -> None:
    config = yaml.safe_load(V0_CONFIG.read_text())
    config["corpus"]["manifest"] = str(ROOT / "corpus" / "manifest.yaml")
    config_path = workspace / "pipeline.yaml"
    config_path.write_text(yaml.safe_dump(config))

    assert main(["parse", "--config", str(config_path)]) == 1

    records = log_records(workspace)
    assert {r["stage"] for r in records} == {"parse"}
    assert any("code at unknown commit" in r["message"] for r in records)
    assert records[-1]["level"] == "ERROR"
    assert records[-1]["message"].startswith("faa-h-8083-30b: ")
    assert "run hangar fetch first" in records[-1]["message"]


def test_chunk_stops_when_nothing_is_parsed_yet(workspace: Path) -> None:
    assert main(["chunk", "--config", str(V0_CONFIG)]) == 1

    records = log_records(workspace)
    assert {r["stage"] for r in records} == {"chunk"}
    assert records[-1]["level"] == "ERROR"
    assert records[-1]["message"].startswith("c1: ")
    assert "run hangar parse first" in records[-1]["message"]


def test_embed_stops_when_nothing_is_chunked_yet(workspace: Path) -> None:
    assert main(["embed", "--config", str(V0_CONFIG)]) == 1

    records = log_records(workspace)
    assert {r["stage"] for r in records} == {"embed"}
    assert records[-1]["level"] == "ERROR"
    assert records[-1]["message"].startswith("c1/fixed512: ")
    assert "run hangar chunk first" in records[-1]["message"]


def test_index_stops_when_nothing_is_chunked_yet(workspace: Path) -> None:
    assert main(["index", "--config", str(V0_CONFIG)]) == 1

    records = log_records(workspace)
    assert {r["stage"] for r in records} == {"index"}
    assert records[-1]["level"] == "ERROR"
    assert records[-1]["message"].startswith("c1__fixed512__bge-m3-dense: ")
    assert "run hangar chunk first" in records[-1]["message"]


def test_search_needs_a_question_on_the_command_line() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["search", "--config", str(V0_CONFIG)])

    assert exit_info.value.code == 2


def test_search_refuses_a_blank_question_before_loading_anything(
    workspace: Path,
) -> None:
    assert main(["search", "  ", "--config", str(V0_CONFIG)]) == 1

    records = log_records(workspace)
    assert {r["stage"] for r in records} == {"search"}
    assert records[-1]["level"] == "ERROR"
    assert "needs a question" in records[-1]["message"]


def test_ask_needs_a_question_on_the_command_line() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["ask", "--config", str(V0_CONFIG)])

    assert exit_info.value.code == 2


def test_ask_refuses_a_blank_question_before_loading_anything(
    workspace: Path,
) -> None:
    assert main(["ask", "  ", "--config", str(V0_CONFIG)]) == 1

    records = log_records(workspace)
    assert {r["stage"] for r in records} == {"ask"}
    assert records[-1]["level"] == "ERROR"
    assert "needs a question" in records[-1]["message"]


@pytest.mark.parametrize("record", [False, True], ids=["screen", "record"])
def test_ask_prints_the_answer_of_a_run_that_shares_its_log_file_run_id(
    record: bool,
    monkeypatch: pytest.MonkeyPatch,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_run_ask(*args: Any, **kwargs: Any) -> str:
        calls.append({"question": args[2], "run_id": args[3], **kwargs})

        return "The answer [1]."

    monkeypatch.setattr("hangar.pipelines.commands.run_ask", fake_run_ask)
    options = ["--record"] if record else []

    assert main(["ask", "Why?", "--config", str(V0_CONFIG), *options]) == 0

    (log_file,) = run_logs(workspace)
    assert calls == [{"question": "Why?", "run_id": log_file.stem, "record": record}]
    assert capsys.readouterr().out == "The answer [1].\n"


@pytest.mark.parametrize("release", [False, True], ids=["trial", "release"])
def test_seed_run_answers_the_seed_set_under_its_log_file_run_id(
    release: bool, monkeypatch: pytest.MonkeyPatch, workspace: Path
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_run_seed(*args: Any, **kwargs: Any) -> None:
        calls.append({"run_id": args[2], **kwargs})

    monkeypatch.setattr("hangar.pipelines.commands.run_seed", fake_run_seed)
    options = ["--release"] if release else []

    assert main(["seed", "run", "--config", str(V0_CONFIG), *options]) == 0

    (log_file,) = run_logs(workspace)
    assert calls == [{"run_id": log_file.stem, "release": release}]


def test_seed_run_stops_without_an_api_key_before_reading_the_questions(
    workspace: Path,
) -> None:
    assert main(["seed", "run", "--config", str(V0_CONFIG)]) == 1

    records = log_records(workspace)
    assert {r["stage"] for r in records} == {"seed run"}
    assert records[-1]["level"] == "ERROR"
    assert "MISTRAL_API_KEY" in records[-1]["message"]


def test_passage_prints_one_page_of_a_parsed_document(
    workspace: Path, fixture_corpus: FixtureCorpus, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture_corpus.copy_raw()
    config = str(fixture_corpus.write_config())
    assert main(["parse", "--config", config]) == 0
    capsys.readouterr()

    assert main(["passage", "example-handbook", "p2", "--config", config]) == 0

    out = capsys.readouterr().out
    assert out.startswith("passage:  example-handbook#p2\n")
    assert "Immediately after the engine starts" in out


def test_passage_without_a_location_lists_the_locations(
    workspace: Path, fixture_corpus: FixtureCorpus, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture_corpus.copy_raw()
    config = str(fixture_corpus.write_config())
    assert main(["parse", "--config", config]) == 0
    capsys.readouterr()

    assert main(["passage", "example-handbook", "--config", config]) == 0

    assert capsys.readouterr().out.splitlines()[0] == "p1  printed label 1-13"


def test_passage_stops_when_the_document_is_not_parsed(workspace: Path) -> None:
    assert main(["passage", "faa-h-8083-30b", "p1", "--config", str(V0_CONFIG)]) == 1

    records = log_records(workspace)
    assert {r["stage"] for r in records} == {"passage"}
    assert "run hangar parse first" in records[-1]["message"]


@pytest.mark.parametrize(
    ("options", "question_id"),
    [(["q-0007"], "q-0007"), (["--all"], None)],
    ids=["one", "all"],
)
def test_seed_review_prints_the_review_of_one_or_every_question(
    options: list[str],
    question_id: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[str | None] = []

    def fake_review_seed(*args: Any) -> str:
        calls.append(args[2])
        return "the review"

    monkeypatch.setattr("hangar.pipelines.commands.review_seed", fake_review_seed)

    assert main(["seed", "review", *options, "--config", str(V0_CONFIG)]) == 0

    assert calls == [question_id]
    assert capsys.readouterr().out == "the review\n"


@pytest.mark.parametrize("options", [[], ["q-0001", "--all"]], ids=["none", "both"])
def test_seed_review_needs_either_a_question_id_or_all(options: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["seed", "review", *options])

    assert exit_info.value.code == 2


def test_seed_review_without_a_seed_run_names_the_missing_answers(
    workspace: Path,
) -> None:
    assert main(["seed", "review", "q-0001", "--config", str(V0_CONFIG)]) == 1

    records = log_records(workspace)
    assert {r["stage"] for r in records} == {"seed review"}
    assert records[-1]["message"] == (
        "results/v0/seed-run.jsonl is missing; run hangar seed run --release first"
    )


class ClosedPipe:
    """Standard output piped into a reader that has gone, as head does."""

    def __init__(self, path: Path) -> None:
        self._file = path.open("w")

    def write(self, text: str) -> int:
        raise BrokenPipeError

    def flush(self) -> None:
        raise BrokenPipeError

    def fileno(self) -> int:
        return self._file.fileno()


def test_seed_review_piped_into_head_stops_quietly(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("hangar.pipelines.commands.review_seed", lambda *_: "text")
    monkeypatch.setattr("sys.stdout", ClosedPipe(workspace / "stdout"))

    assert main(["seed", "review", "--all", "--config", str(V0_CONFIG)]) == 0

    assert {r["level"] for r in log_records(workspace)} == {"INFO"}
