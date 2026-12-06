# ADR-0009: Build artifacts carry the hash of the configuration they read

- **Status:** accepted
- **Date:** 2026-12-06
- **Issue:** #118

## Context

Every artifact records the configuration hash that produced it. Until now, every build stage (parse, chunk, embed, index) stamped the SHA-256 of the whole pipeline file into its outputs: the parse report, the parsed files, the chunk and vector `meta.json`, and `index-manifest.json`.

DVC, however, reruns a stage only when one of its own `params` in `dvc.yaml` changes. #102 added `evaluation.seed_set` to the pipeline file. That changed the whole-file hash, but no build stage lists `evaluation`, so DVC reran none of them: the committed parse, chunk and vector artifacts kept the old hash (`dfc228d1…`), while the index manifest, rebuilt on every repro, took the new one (`aadfb1ba…`). `results/v0/` ended up holding two hashes for one configuration.

The #34 check on a clean clone then failed. The clone has no data, so every stage ran, stamped the new hash and rewrote tracked files: `results/v0/parse-report.json` and the parse, chunk and embed entries of `dvc.lock`. The release seed run refuses a checkout with changes, so `make reproduce` stopped.

The same thing happens after any change to a section a build stage doesn't read: DVC is right not to rerun the stage, and the stage's stamp is then wrong.

The committed release seed run and its hand scores (`results/v0/seed-run.jsonl`, `run.json`, `scoring.csv`, `summary.json`) record the whole-file hash `aadfb1ba…`. Mistral Small 4 is not deterministic at temperature 0, so that run can't be redone: its hash must keep its meaning.

## Decision

Each build stage stamps the hash of exactly the configuration keys it reads, which are its `params` in `dvc.yaml`. Run records keep the hash of the whole file.

- `core.config.STAGE_CONFIG_KEYS` lists each build stage's keys, and `stage_config_hash(config, stage)` hashes them:

  | Stage | Keys |
  | --- | --- |
  | parse | `corpus`, `parsing`, `run.name` |
  | chunk | `corpus.snapshot`, `chunking`, `embedding.model`, `embedding.revision` |
  | embed | `corpus.snapshot`, `chunking`, `embedding` |
  | index | `corpus.snapshot`, `chunking`, `embedding`, `index`, `run.name` |

- **One canonical form.** The chosen values keep their place in the configuration's nesting and are written as JSON with sorted keys, no spaces, in UTF-8, the same form as the whole-file hash. `run.name` and `chunking.size` give `{"chunking":{"size":512},"run":{"name":"v0"}}`. Choosing every section gives exactly the whole-file hash.
- **A test keeps the keys and `dvc.yaml` in sync** (`tests/integration/test_dvc_stages.py`): each build stage's keys must equal its DVC params, and every DVC stage other than fetch and seed-run must have a list.
- **Run records keep the whole-file hash** (`config_hash`): `run.json`, `summary.json`, the release card's check that the two match, and the run ID. A run reads the whole configuration, and the committed baseline stays valid unchanged.
- The field in each artifact keeps its name, `config_hash`, so the files keep their schema.

## Alternatives

- **Add every section to every stage's DVC params.** A change to any section would then rerun every stage, including the 16-minute embed, for a changed note or seed-set name. It hides the problem by doing work for nothing.
- **Stamp no configuration hash in build artifacts.** The artifacts already record what matters to them (snapshot, chunker, embedder, model revision), and `dvc.lock` records the params. But the hash is the quick check that two artifacts come from the same settings, and CLAUDE.md asks every artifact for one.
- **Hash the stage's keys as a flat list of dotted keys and values.** It works as well, but loses the property that choosing every section gives the whole-file hash, which makes the form easy to explain and to check.
- **Move the release seed run to the stage hash too.** The committed `run.json` and `summary.json` would no longer match the code's definition, and the run can't be redone to restamp them.

## Consequences

- A configuration change restamps exactly the artifacts DVC rebuilds, so a clean clone rebuilds byte-identical files, and the release seed run starts from a clean checkout.
- Every committed build artifact must be rebuilt once to carry its stage hash: parse, chunk, embed (about 16 minutes on the laptop GPU) and index, then `dvc commit -f seed-run`, since the seed run's code dependencies and the index manifest change without the run being redone. That is a separate data pull request on `main`.
- A build artifact's hash and a run's hash are different things and are never compared. Nothing in the code compares them today.
- A new build stage, or a new key a stage reads, needs its entry in `STAGE_CONFIG_KEYS` and in `dvc.yaml`; the sync test fails until both agree.
- The seed run's DVC params don't cover every section either (not `parsing`, `run.seed` or `run.notes`), and its record keeps the whole-file hash. After a change to one of those keys, DVC doesn't rerun it, and the committed `run.json` keeps the hash of the configuration that run actually used, which is right for the record of a past run. A parsing change still reaches the seed run through the index manifest.
