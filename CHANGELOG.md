# Changelog

Each Hangar version has one section, with one subsection per tag. A milestone ends with a pre-release tag (`v0.0.0a0` for M0), and a version ends with its release (`v0.0.0` for v0).

## v0 · Baseline (in progress)

### Unreleased · M6 Release v0

Added:

- `hangar release-card --date <day>`, which prints the release card from `results/v0/summary.json` and `run.json`: version, date, git tag, commit, corpus snapshot, evaluation set, models, the seed run's tokens, cost and time, and the seed set results. `--readme` rewrites the README results table between its marker lines. Every figure comes from a file, and the card holds counts, IDs and hashes only (#96).
- The seed set has a name, `s1`, set in the pipeline file as `evaluation.seed_set` and kept in `run.json` and `summary.json`. The release card shows it with the questions file's SHA-256, and refuses results that name different sets. The card also shows where the seed run embedded the questions, from `run.json`'s `embedding_hardware` (#102).
- The run record keeps the hardware the embedding model ran on, as `embedding_hardware`: the torch device, such as `cuda:0`, and the GPU's name on CUDA. The embedder reports it at run time (#97).
- `make reproduce` answers the seed set again: after `dvc repro`, it forces the seed-run stage alone. A release seed run that finds a scoring sheet scored by hand no longer fails: it keeps the published results, leaves its own files in `data/runs/<run ID>/`, says so in its log, and succeeds (#118).

Fixed:

- The DVC stages follow the pipeline configuration: their paths read the snapshot, run name, manifest and prompt from `configs/pipelines/v0.yaml`, and chunk and embed declare the whole snapshot folder, so a new chunk size reruns chunk, embed, index and the seed run instead of writing outside the tracked outputs. Every stage now lists the code, manifest and settings it reads, and a test checks that each stage writes only inside its declared outputs, whatever the configuration (#34).
- The data card gives the measured sizes of C1: characters, passages, and empty and garbled pages per document, 3,627 chunks and 1,851,452 tokens. It lists the left-out Standard 571 appendices as a gap. `docs/architecture.md` now holds the failure-cause table of #32 (#98).
- Only a release run publishes: `hangar seed run` without `--release` keeps its files in its run folder and says so, and `hangar seed summarize` refuses results whose `run.json` is missing, isn't a release run, or has no commit or a dirty one (#97).
- Each build artifact (parse report and parsed files, chunk and vector `meta.json`, index manifest) carries the hash of the configuration keys its stage reads, which are its DVC params, instead of the whole pipeline file's hash. A config change DVC doesn't rerun a stage for, such as #102's `evaluation.seed_set`, no longer leaves committed artifacts with a hash a clean clone rewrites. A test keeps the keys and `dvc.yaml` in sync. Run records keep the whole-file hash, so the committed seed run stays valid. ADR-0009 records the decision (#118).

### 0.0.0a5 · M5 Seed set (2026-12-06)

The seed set: 50 questions written by hand before Hangar answered anything, the first release seed run, and its scores by hand. `hangar seed run` answers the set, `hangar seed review` prints what's needed to score one answer, and `hangar seed summarize` turns the scored sheet into `results/v0/summary.json`. On seed set `s1`, 27 answers are fully correct, 17 partly and 6 wrong; 24 have no failure on any dimension.

Added:

- The seed set `s1`: 50 questions written by hand in `eval/seed/questions.jsonl`, in the target mix (8 lookup, 8 table, 7 procedure, 5 explanation, 8 regulatory, 5 identifier, 4 multi-part and 5 unanswerable), with 94 evidence quotes from 10 documents of C1 and a reference answer for each. They are committed before the first seed run, under CC BY 4.0 (`eval/seed/LICENSE`) (#30).
- The tools for writing the seed questions: the question record model, pulled forward from #31; a check of `eval/seed/questions.jsonl` that lists every problem by question, the mix counts included; a corpus test that finds each evidence quote word for word in its passage; and `hangar passage`, which prints the parsed text of a page or section to copy quotes from (#89).
- `hangar seed run` and its DVC stage: every seed question answered through the answer pipeline, with `results/v0/seed-run.jsonl`, `run.json` and an empty scoring sheet, `results/v0/scoring.csv`, whose retrieval column proposes hit, partial or miss from a search for each evidence quote in the top 5 chunks. An invalid question record stops the run with its question ID and field, `--release` refuses a checkout with changes, and a new run never replaces a sheet scored by hand (#31).
- `hangar seed review <question_id>` (or `--all`), which prints what's needed to score a seed answer by hand: the question and its key facts, the evidence, the answer with its citations, the 5 retrieved chunks with their text and the evidence quotes each contains, and the question's row of `scoring.csv`. It reads the chunk text from the local chunks file, writes no file and calls no language model (#114).
- `hangar seed summarize`, which turns the scored sheet into `results/v0/summary.json`: the count of each score on each rubric dimension and of each failure cause, and the answers to answerable questions without a valid citation. It refuses an incomplete sheet, listing each missing row or score by question (#33).
- A failure cause for answers that leave out a key fact the retrieved text held, `G5`, so that `OK` marks only answers with no failure on any dimension (#32).
- The scored seed run of seed set `s1`: `results/v0/scoring.csv` scored by hand on the five rubric dimensions, and `results/v0/summary.json` with the counts (#32).
- One uv version for everyone: CI pins uv 0.13.8, and `pyproject.toml` refuses uv older than 0.12.22, so no local uv rewrites `uv.lock` in an older format than Dependabot's. The README names the version and how to install it (#91).

### 0.0.0a4 · M4 Answering (2026-11-26)

The answering path: `hangar ask` retrieves the top 5 chunks, renders the v0 prompt, asks Mistral Small 4 and prints an answer whose numbered citations name a document and its pages or sections, ending with the study-aid notice. `--record` writes the answer and run records with their cost.

Added:

- The v0 prompt `prompts/answer-v0.md`, which asks for a numbered citation after every claim and labels each source with its authority, type and content date, and the prompt renderer, which returns the messages and the numbered source map. A test pins each prompt file's hash, so prompts are never edited in place (#24).
- The language model client interface, the Mistral client for `mistral-small-2603` with a limit of one request per second and retries on 429 and 5xx answers, the fake client for tests, a live test marked `llm`, and ADR-0007 on Mistral Small 4 through the API. The downloader's request spacing, retryable statuses and backoff moved to `hangar.pacing`, which both now share (#25).
- The citation parser, which turns each marker such as `[2]` in an answer into a citation with its chunk, document and pages or sections, and flags a marker outside the source map as invalid (#26).
- Firmer tests and checks: shared test builders in `tests/builders.py`, a guard that refuses network connections in tests not marked `model`, `llm` or `corpus`, a ban on `while True` in `make check` and pre-commit, ruff's `DTZ` rules, and an import-linter contract that keeps I/O modules out of `hangar.core` (#81).
- Answer and run records, the run recorder that writes them to `results/` as JSON lines and `run.json`, and cost tracking from the configuration's price table, with the free-tier cost and the list-price cost of every answer. A release run refuses a checkout with changes. Run IDs are now the start time plus a short configuration hash, shared by the log file and the run record, and every command that succeeds logs its duration (#27).
- The answer pipeline and `hangar ask`, which answers a question from the top 5 chunks and prints each cited source with its document, pages or sections, authority and type, content date and attribution from `NOTICE.md`, flags invalid citation markers, and ends every answer with the study-aid notice. `--record` writes the answer record and the run record under the command's run ID (#28).
- A tighter agent setup: `make fix` formats the code and applies ruff's safe fixes, a shared `.claude/settings.json` refuses `git commit` and `git push` with `--no-verify`, the pull request template drops its CI checkbox, and CLAUDE.md matches the code again (#86).
- An end-to-end test that runs fetch, parse, chunk, embed, index and ask on the fixture corpus with no network, model or secret, and checks that each citation names the pages or sections of its chunk. The stage tests now share one fixture corpus, whose manifest gets real hashes when the tests run (#29).

### 0.0.0a3 · M3 Chunk, embed, index (2026-11-18)

The last three build stages: `hangar chunk`, `hangar embed` and `hangar index` turn the parsed C1 text into 3,627 chunks of up to 512 BGE-M3 tokens, embed them with BGE-M3 and load them into Qdrant. `hangar search` returns the top 5 chunks for a question.

Added:

- The fixed-token chunker with BGE-M3's tokenizer, `hangar chunk` and its DVC stage, and ADR-0006 on counting tokens with the embedder's tokenizer (#20).
- The BGE-M3 dense embedder through sentence-transformers, the hash embedder for tests, `hangar embed` with its Parquet vectors file and its DVC stage, and how to run it on a notebook GPU (#21).
- The Qdrant vector index, collection naming, `hangar index` with the committed index manifest `results/v0/index-manifest.json` and its DVC stage, and ADR-0008 on rebuilding the collection on every run (#22).
- The retriever interface, the dense retriever, the fixed retriever for tests, and `hangar search`, which prints the top 5 chunks for a question with their scores, documents, pages or sections (#23).

### 0.0.0a2 · M2 Parsing (2026-11-14)

The second build stage: `hangar parse` turns the 18 documents of C1 into one canonical text each, split into passages by page or section, and checks the results against thresholds.

Added:

- The parsed document and passage models, text normalisation, the mapping from character ranges to pages or sections, and ADR-0005 on locations and identifiers (#15).
- The PDF parser: one passage per page with its printed label, warnings for empty and garbled pages, the rule that only `parsing` and `pipelines` import pypdfium2, and ADR-0004 on pypdfium2 (#16).
- The CAR parser: one passage per section of Subparts 571 and 573, with its heading path, read from the Justice Canada XML with lxml (#17).
- The Transport Canada HTML parser: a front-matter passage, then one passage per numbered section of the standards and ACs. The content selectors are now XPath expressions, and `corpus/c1-scope.md` records Standard 571's appendices as left out of C1 (#18).
- `hangar parse` and its DVC stage: every document of the snapshot parsed into `data/parsed/c1`, the committed parse report `results/v0/parse-report.json`, and data checks with thresholds in `parsing.checks` (#19).

### 0.0.0a1 · M1 Corpus C1 (2026-11-05)

Corpus C1 and the first build stage: `hangar fetch` downloads its 18 documents and checks each one against the manifest's SHA-256.

Added:

- Environment settings, the pipeline configuration schema with `configs/pipelines/v0.yaml`, and the configuration hash (#9).
- One `hangar` subcommand per stage, structured logs that carry the run ID, stage and document and redact the API key, and `hangar doctor` (#10).
- The C1 corpus manifest with 18 documents, the list in `configs/corpus/c1.yaml`, and a record of how the scope rule was applied (#11).
- Validation of the corpus manifest, and a loader that returns the active documents of a snapshot (#12).
- `hangar fetch` and its DVC stage: the downloader, the hash checks and the fetch log. The Transport Canada pages now come from fixed Wayback Machine snapshots, and each manifest entry gains an `official_url` for citations (#13).
- `NOTICE.md` with each source's reuse terms and attribution, the C1 data card draft, and ADR-0003 on licences (#14).

### 0.0.0a0 · M0 Repository and tooling (2026-11-04)

The repository, its tooling and CI, before the first pipeline feature. No pipeline code yet.

Added:

- The uv project for Python 3.12, with locked dependencies and the `hangar` command, which prints its version (#2).
- Ruff, mypy in strict mode, and import-linter contracts for the package layers (#3).
- Pre-commit hooks with the gitleaks secret scanner, and ignore rules for data, secrets and caches (#4).
- CI on every pull request, Dependabot, and the pull request template. `main` now requires a passing CI run and squash merges (#5).
- Docker Compose for Qdrant v1.20.0, the Makefile and an empty DVC pipeline (#6).
- The README, the MIT licence, this changelog, the architecture page, the ADR template and the backlog (#7).
- ADR-0001 (Qdrant as the vector store) and ADR-0002 (reproduction through DVC stages) (#8).
