"""
The DVC stages follow the pipeline configuration, not just v0's values.

``dvc.yaml`` names each stage's outputs. If a path there hard-codes a value
that comes from the configuration, such as the chunk size in ``fixed512``, a
changed configuration makes the stage write somewhere DVC doesn't track.
These tests build the fixture corpus with a configuration that differs from
v0 in every value that names a folder, and check that every file each stage
writes lies inside one of the outputs ``dvc.yaml`` declares for it.

DVC itself is not installed in CI, so the tests read ``dvc.yaml`` as YAML
and fill in its ``${…}`` variables from the configuration.

A build stage stamps its outputs with the hash of the configuration keys
it reads (ADR-0009), and those keys must be its DVC params. Otherwise a
stage DVC doesn't rerun keeps an old hash that a clean clone rewrites.
"""

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from qdrant_client import QdrantClient

from hangar.chunking.fixed import FixedTokenChunker
from hangar.chunking.tokens import WhitespaceCounter
from hangar.core.chunks import chunker_id
from hangar.core.config import STAGE_CONFIG_KEYS, BuildStage, PipelineConfig
from hangar.core.vectors import embedder_id
from hangar.embedding.embedder import HashEmbedder
from hangar.indexing.naming import collection_name
from hangar.indexing.qdrant import QdrantIndex
from hangar.pipelines.chunk import run_chunk
from hangar.pipelines.config import load_pipeline_config
from hangar.pipelines.embed import run_embed
from hangar.pipelines.fetch import run_fetch
from hangar.pipelines.index import run_index
from hangar.pipelines.parse import run_parse
from hangar.pipelines.settings import Settings
from tests.fixture_corpus import ROOT, FixtureCorpus

DVC_FILE = ROOT / "dvc.yaml"
PIPELINE_FILE = "configs/pipelines/v0.yaml"
VARIABLE = re.compile(r"\$\{([\w.]+)\}")
# The run logs are not stage outputs: each run writes its own.
LOGS = Path("data/logs")
# Stages that stamp no configuration hash of their own: fetch writes only
# the documents, and the seed run's record carries the whole-file hash.
STAGES_WITHOUT_STAGE_HASH = {"fetch", "seed-run"}


def variant_config(corpus: FixtureCorpus) -> tuple[dict[str, Any], PipelineConfig]:
    """
    The fixture configuration, changed in every value that names a folder.

    Returns:
        The configuration as plain data, to fill in ``dvc.yaml``, and the
        same configuration loaded.
    """
    data = yaml.safe_load(corpus.write_config().read_text())
    data["chunking"]["size"] = 64
    data["chunking"]["overlap"] = 8
    data["embedding"]["model"] = "example/other-model"
    data["run"]["name"] = "v9"

    path = corpus.folder / "variant.yaml"
    path.write_text(yaml.safe_dump(data))

    return data, load_pipeline_config(path)


def look_up(values: dict[str, Any], dotted: str) -> str:
    """
    The value at a dotted key such as ``corpus.snapshot``.
    """
    value: Any = values

    for key in dotted.split("."):
        value = value[key]

    return str(value)


def fill_in(text: str, values: dict[str, Any]) -> str:
    """
    Replace each ``${key}`` in a ``dvc.yaml`` string with its value.
    """
    return VARIABLE.sub(lambda match: look_up(values, match[1]), text)


def path_of(entry: str | dict[str, Any]) -> str:
    """
    The path of a ``deps`` or ``outs`` entry, with or without options.
    """
    return entry if isinstance(entry, str) else next(iter(entry))


def declared_outputs(stage: str, values: dict[str, Any]) -> list[Path]:
    """
    The outputs ``dvc.yaml`` declares for a stage, filled in from a config.
    """
    stages = yaml.safe_load(DVC_FILE.read_text())["stages"]

    return [Path(fill_in(path_of(out), values)) for out in stages[stage]["outs"]]


def files_under(folder: Path) -> dict[Path, bytes]:
    """
    Every file under a folder, by its path relative to the folder.
    """
    return {
        path.relative_to(folder): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


def written_by(folder: Path, run: Callable[[], object]) -> list[Path]:
    """
    Run a stage and list the files it created or changed under a folder.
    """
    before = files_under(folder)
    run()
    after = files_under(folder)

    return sorted(path for path, data in after.items() if before.get(path) != data)


def is_inside(path: Path, folders: list[Path]) -> bool:
    """
    Whether a path is one of the folders, or lies somewhere below one.
    """
    return any(path == folder or folder in path.parents for folder in folders)


def test_dvc_reads_its_variables_from_the_pipeline_file() -> None:
    sources = yaml.safe_load(DVC_FILE.read_text())["vars"]

    assert [source.split(":")[0] for source in sources] == [PIPELINE_FILE]


def declared_params(stage: str) -> list[str]:
    """
    The keys of the pipeline file that ``dvc.yaml`` lists as a stage's params.
    """
    stages = yaml.safe_load(DVC_FILE.read_text())["stages"]
    entries = stages[stage]["params"]

    return [key for entry in entries for key in entry[PIPELINE_FILE]]


def test_every_build_stage_has_its_list_of_hashed_config_keys() -> None:
    stages = yaml.safe_load(DVC_FILE.read_text())["stages"]

    assert set(STAGE_CONFIG_KEYS) == set(stages) - STAGES_WITHOUT_STAGE_HASH


@pytest.mark.parametrize("stage", sorted(STAGE_CONFIG_KEYS))
def test_a_build_stage_hashes_exactly_the_config_keys_dvc_tracks_for_it(
    stage: BuildStage,
) -> None:
    assert sorted(STAGE_CONFIG_KEYS[stage]) == sorted(declared_params(stage))


def test_every_file_a_stage_writes_is_inside_its_declared_outputs(
    fixture_corpus: FixtureCorpus, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The fixture's temporary folder stands in for the repository root, so
    # its data/ and results/ match the paths in dvc.yaml.
    root = fixture_corpus.folder
    monkeypatch.chdir(root)
    values, config = variant_config(fixture_corpus)
    settings = Settings(_env_file=None)
    results = Path("results")
    name = collection_name(
        config.corpus.snapshot,
        chunker_id(config.chunking),
        embedder_id(config.embedding),
    )
    client = QdrantClient(":memory:")
    chunker = FixedTokenChunker(WhitespaceCounter(), config.chunking)
    stages: dict[str, Callable[[], object]] = {
        "fetch": lambda: run_fetch(settings, config, fixture_corpus.downloader),
        "parse": lambda: run_parse(settings, config, results_dir=results),
        "chunk": lambda: run_chunk(settings, config, chunker),
        "embed": lambda: run_embed(settings, config, HashEmbedder()),
        "index": lambda: run_index(
            settings, config, results, QdrantIndex(client, name)
        ),
    }

    for stage, run in stages.items():
        outputs = declared_outputs(stage, values)
        written = [path for path in written_by(root, run) if LOGS not in path.parents]

        assert written, f"{stage} wrote nothing"
        assert [path for path in written if not is_inside(path, outputs)] == [], (
            f"{stage} wrote outside its outputs {outputs}"
        )

    client.close()
