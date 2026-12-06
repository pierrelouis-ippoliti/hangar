# Backlog

v0 is deliberately naive, so its scores give later versions an honest baseline. Improvement ideas are parked here instead of being slipped into v0. Each one becomes a measured change in a later version, and is kept only if its metric improves.

| Idea | Why it might help | Planned version |
| --- | --- | --- |
| Remove repeated page headers and footers | They add noise to chunks and their embeddings | v2 · Parsing and chunking |
| Read tables as tables | v0 flattens them into text, which breaks rows apart | v2 · Parsing and chunking |
| Normalise with NFC instead of NFKC | NFKC turns `m²` into `m2` and `½` into `1⁄2`, which changes technical values in quotes | v2 · Parsing and chunking |
| Compare pypdfium2 with Docling | Docling recovers layout, headings and tables | v2 · Parsing and chunking |
| Chunks that follow section structure | Fixed 512-token windows cut sections in the middle | v2 · Parsing and chunking |
| Sweep chunk size and overlap | 512 tokens without overlap is a starting point, not a measured choice | v2 · Parsing and chunking |
| BM25 and BGE-M3 sparse vectors next to dense search | Exact matching should help questions that quote section, AC or part numbers | v3 · Hybrid search |
| Rerank the top candidates with a cross-encoder | It should push the right passage higher, at some cost in latency | v4 · Reranking |
| LoRA fine-tuning of the embedder and the reranker | Maintenance vocabulary is narrow and specialised | v5 · Domain fine-tuning |
| Query rewriting, HyDE, parent-child chunks, contextual enrichment | Vague or multi-part questions are hard to match | v6 · Advanced retrieval |
| Filter or weight results by authority when a question is about one regulator | In #23's manual searches, a question about Canadian AMO records found an FAA passage on 14 CFR 43.9 in its top 5 | v6 · Advanced retrieval |
| Keep a chunk's text from closing its `<source>` element | v0 puts chunk text in the prompt unchanged, so a chunk containing `</source>` would end its source early and the rest could read as instructions. No C1 chunk is known to contain it; v11's red-team tests should check | v11 · Guardrails and governance |
| Compare a reproduced seed run with the published one | `make reproduce` keeps its rerun in `data/runs/`; a report of which questions got the same top 5 chunks and which answers changed would show what reproduced, without reading the files by hand | v1 · Evaluation set |
| Structured answers, citation checking and an abstention policy | Every claim should trace to a passage, and the system should say when it has no answer | v7 · Grounded answers |
| Move each document's `publisher` into `corpus/manifest.yaml` | v0's attribution derives the publisher from authority and type in code (the CARs name the Department of Justice Canada); a manifest field makes attribution data instead of a rule | The next corpus snapshot |
| Keep the embedding model loaded between questions | Each `hangar search` loads BGE-M3 (2.3 GB) again, about 9 seconds per question on the laptop | v9 (remote embedder and LLM clients) |
