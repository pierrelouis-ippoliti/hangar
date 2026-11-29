# Data card: corpus snapshot C1

- **Status:** draft, updated for release v0 (#35). The file sizes and page counts come from the downloaded files, the text kept from the parse report [`results/v0/parse-report.json`](../results/v0/parse-report.json), and the chunk and token counts from the `meta.json` that `hangar chunk` writes next to the chunks. The seed-set findings come after the hand scoring (#32).
- **Snapshot:** C1, the corpus of every version up to v9.
- **Downloaded:** 2026-11-05, by `hangar fetch`. The FAA and CAR hashes were first computed on 2026-11-04.

## What C1 holds

C1 follows a rule rather than a hand-picked list: **the three FAA maintenance technician handbooks, plus everything Transport Canada numbers 571 or 573.** [`corpus/c1-scope.md`](../corpus/c1-scope.md) records how the rule was applied and what it left out. [`corpus/manifest.yaml`](../corpus/manifest.yaml) lists each document with its source, dates and SHA-256.

All 18 documents are in English. Their files take 424,663,275 bytes.

| Group | Documents | Format | Downloaded from |
| --- | --- | --- | --- |
| FAA handbooks | 3 | PDF | faa.gov |
| Canadian Aviation Regulations | 1 (Subparts 571 and 573 kept) | XML | GitHub, `justicecanada/laws-lois-xml`, at a pinned commit |
| Transport Canada standards | 2 | HTML | Wayback Machine snapshots of tc.canada.ca |
| Transport Canada advisory circulars | 12 | HTML | Wayback Machine snapshots of tc.canada.ca |

## Measured sizes

**FAA handbooks**, all 2023 editions:

| ID | Pages | Bytes |
| --- | ---: | ---: |
| `faa-h-8083-30b` (General) | 677 | 92,539,602 |
| `faa-h-8083-31b` (Airframe) | 1,052 | 111,959,636 |
| `faa-h-8083-32b` (Powerplant) | 500 | 214,668,861 |

The page counts are those of the PDF files, as reported by `pdfinfo`, front matter included.

**Canadian Aviation Regulations:** `car-sor-96-433`, 4,495,496 bytes, consolidated to 2026-06-18. The file holds all the regulations. The 31 sections kept are 571.01 to 571.13, 573.01 to 573.15, and 573.30 to 573.32.

**Transport Canada pages:** the words are those inside each page's `<main>` element. That count includes a few navigation words, such as the "Date modified" line, so it is slightly above the text the parser keeps.

| ID | Words | Bytes |
| --- | ---: | ---: |
| `tc-std-571` | 7,577 | 105,205 |
| `tc-std-573` | 7,912 | 107,663 |
| `tc-ac-571-002` | 4,040 | 76,790 |
| `tc-ac-571-004` | 1,647 | 52,058 |
| `tc-ac-571-006` | 2,855 | 73,882 |
| `tc-ac-571-024` | 4,604 | 75,758 |
| `tc-ac-571-025` | 4,413 | 70,466 |
| `tc-ac-571-026` | 3,002 | 66,586 |
| `tc-ac-573-002` | 2,012 | 55,541 |
| `tc-ac-573-003` | 1,662 | 56,685 |
| `tc-ac-573-006` | 1,958 | 55,920 |
| `tc-ac-573-008` | 5,002 | 82,564 |
| `tc-ac-573-009` | 1,852 | 54,332 |
| `tc-ac-573-010` | 3,397 | 66,230 |

### Text kept by the parsers

These counts come from the parse report of v0's configuration. Characters are those of each document's canonical text, after normalisation ([ADR-0005](adr/0005-locations-and-identifiers.md)). A PDF has one passage per page. A Transport Canada page has one passage per numbered section, plus one front-matter passage for the text before the first section. The CAR passages are its 31 kept sections.

| ID | Characters | Passages | Pages or sections | Empty pages | Garbled pages |
| --- | ---: | ---: | ---: | ---: | ---: |
| `faa-h-8083-30b` | 2,316,551 | 677 | 677 pages | 1 | 1 |
| `faa-h-8083-31b` | 3,443,249 | 1,052 | 1,052 pages | 1 | 1 |
| `faa-h-8083-32b` | 1,826,951 | 500 | 500 pages | 1 | 0 |
| `car-sor-96-433` | 43,277 | 31 | 31 sections | | |
| `tc-std-571` | 50,076 | 14 | 13 sections | | |
| `tc-std-573` | 51,724 | 16 | 15 sections | | |
| `tc-ac-571-002` | 26,298 | 24 | 23 sections | | |
| `tc-ac-571-004` | 11,257 | 18 | 17 sections | | |
| `tc-ac-571-006` | 18,296 | 25 | 24 sections | | |
| `tc-ac-571-024` | 29,142 | 32 | 31 sections | | |
| `tc-ac-571-025` | 28,123 | 27 | 26 sections | | |
| `tc-ac-571-026` | 19,369 | 16 | 15 sections | | |
| `tc-ac-573-002` | 13,160 | 17 | 16 sections | | |
| `tc-ac-573-003` | 11,493 | 17 | 16 sections | | |
| `tc-ac-573-006` | 12,960 | 22 | 21 sections | | |
| `tc-ac-573-008` | 32,039 | 39 | 38 sections | | |
| `tc-ac-573-009` | 12,206 | 22 | 21 sections | | |
| `tc-ac-573-010` | 21,525 | 25 | 24 sections | | |
| **Total** | **7,967,696** | **2,574** | | **3** | **2** |

The FAA handbooks hold 95% of the text. The empty pages are the three handbooks' covers: page 1 of each gives no text. A garbled page holds control, private-use or unassigned characters: page 404 of `faa-h-8083-30b` (printed 10-28) has 24, and page 570 of `faa-h-8083-31b` has one.

### Chunks and tokens

v0 cuts the parsed text into chunks of at most 512 tokens, counted with BGE-M3's tokenizer at its pinned revision, without overlap ([ADR-0006](adr/0006-tokens-counted-with-the-embedder-tokenizer.md)). C1 gives **3,627 chunks**, whose token counts add up to **1,851,452 tokens**.

## Known gaps

- **Only English.** The French versions of the Transport Canada documents are left out, and nothing is translated.
- **Documents the rule leaves out.** Subparts 571 and 573 refer to other standards, such as Standard 625 (Aircraft Equipment and Maintenance), and to other parts of the CARs. None of them are in C1, so a question that depends on them can't be fully answered.
- **Standard 571's appendices.** Appendices A to M (there is no Appendix I) sit on a separate Transport Canada page, which C1 doesn't include, although Standard 571 links to them throughout. A question whose answer is in an appendix can't be answered from C1. C1 stays frozen at 18 documents, so the appendices are a candidate for a later snapshot ([`corpus/c1-scope.md`](../corpus/c1-scope.md)).
- **A cancelled circular.** AC 571-005 (Major Repair After Substantial Damage) was cancelled on 2024-11-15 for "misleading information". It stays in the manifest on record but is never fetched. Questions on that subject are candidates for the unanswerable part of the seed set.
- **Fixed points in time.** The CARs are consolidated to 2026-06-18. Each Transport Canada page is the latest Wayback Machine capture made after its last change, taken between 2026-03-11 and 2026-08-13. A later change to any document reaches Hangar only in a new snapshot, C2.
- **Figures and tables.** v0 reads text only. The handbooks' diagrams and photos are not searchable, tables lose their layout, and text inside images is lost.
- **Unreadable characters.** Two handbook pages hold characters that don't read as text (see above), so a little of their text can't be read or searched.
- **Images credited to other people.** Some handbook figures come from outside contributors under their own terms. See [`NOTICE.md`](../NOTICE.md).

## Seed-set findings

<!-- PLACEHOLDER: filled in after the seed run is scored by hand (#32). -->

*To be written after #32:* what the scored seed run shows about the corpus, such as questions that failed because their evidence was lost in parsing (cause P1) or sits outside C1.

## Licences

See [`NOTICE.md`](../NOTICE.md) for each source's terms and attribution, and [ADR-0003](adr/0003-licences.md) for Hangar's own licences.
