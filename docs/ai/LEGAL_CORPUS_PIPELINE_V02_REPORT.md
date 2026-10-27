# Legal Corpus Pipeline v0.2.1 — Dataset Trial & Chunk Quality Report

**Run date:** 2026-10-27 (local workspace time)  
**Purpose:** bounded technical sample, not a full-dataset evaluation or legal approval.

## Pinned inputs

- Dataset: [`th1nhng0/vietnamese-legal-documents`](https://huggingface.co/datasets/th1nhng0/vietnamese-legal-documents/tree/8977887f17be2defae4c5171d55562e1cde7d695)
- Dataset revision: `8977887f17be2defae4c5171d55562e1cde7d695`
- Model/tokenizer: [`bkai-foundation-models/vietnamese-bi-encoder`](https://huggingface.co/bkai-foundation-models/vietnamese-bi-encoder/tree/84f9d9ada0d1a3c37557398b9ae9fcedcdf40be0)
- Model revision: `84f9d9ada0d1a3c37557398b9ae9fcedcdf40be0`
- Optional environment: `datasets==4.4.2`, `transformers==4.38.2`, `pyvi==0.1.1`.

The dataset adapter read the current `metadata` and `content` configs and joined their string
`id` values. The dataset card reports 171,556 metadata records and 170,824 content records;
this run scanned all metadata but only a bounded prefix of content, so it cannot measure the
full missing-content or duplicate-ID rates. [Dataset card](https://huggingface.co/datasets/th1nhng0/vietnamese-legal-documents)

The model repository documents PyVi word segmentation before PhoBERT tokenization and a
256-token sentence-transformer sequence limit. The implementation pinned both the tokenizer
repo revision and the PyVi package version, counts special tokens, disables truncation, and
does not load model weights or produce vectors. [Model card](https://huggingface.co/bkai-foundation-models/vietnamese-bi-encoder)

## Results

| Measure | First 100 content rows | Resumed through 1,000 content rows |
|---|---:|---:|
| Metadata rows read | 171,556 | 171,556 |
| Content rows joined | 100 | 1,000 |
| Already checkpointed and skipped in this run | 0 | 100 |
| Parser/chunker terminal status | 20 chunked, 70 review, 10 rejected | 210 chunked, 708 review, 82 rejected |
| Quarantine distribution | 56 parser review, 14 chunk review, 10 rejected | 532 parser review, 176 chunk review, 82 rejected |
| Parent contexts | 68 | 661 |
| Logical retrieval chunks | 105 | 997 |
| Token verified logical chunks | 75 | 744 |
| Token unverified logical chunks | 30 | 253 |
| Verified embedding segment candidates | 77 | 750 |
| Maximum verified input length | ≤256 | 256 |
| Verified candidates over 256 tokens | 0 | 0 |
| Conflicting/identical duplicate content IDs in sample | 0 / 0 | 0 / 0 |
| Processing errors | 0 | 0 |

For the 1,000-row run, the 744 token-verified logical chunks produced 750 segments: six
over-limit clauses were safely divided at parser Points while retaining clause/article context.
No other over-limit chunk was fragmented. Those without a safe boundary were quarantined for
review. Logical `source_text`, parent contexts and source spans remain unchanged.

The 100-row counts are reconstructed from the first 100 content-row IDs in the final pinned
SQLite checkpoint, after resume to 1,000. The initial 100-run command exited successfully and
its peak memory was captured, but its stage-specific metrics file was overwritten by the
subsequent resume before sample-size snapshots were implemented. Its exact wall time and JSONL
byte counts are therefore unavailable. New runs preserve `metrics_sample_<N>.json`.

## Chunk categories and eligibility at 1,000 rows

| Type | Count | Embedding/citation treatment |
|---|---:|---|
| `article` | 599 | Experimental token check only; never production-citable here |
| `clause` | 145 | Experimental token check only; never production-citable here |
| `preamble` | 210 | Context-only |
| `amendment_instruction` | 22 | Blocked as unverified amendment |
| `quoted_provision` | 21 | Blocked as unverified quote; not consolidated law |

Of the 997 logical chunks, 744 passed the experimental token gate, 210 are context-only, 43
are blocked amendment/quoted content and these 253 context-only or blocked chunks were not
token-verified for embedding. All 997 have
`production_citation_eligible=false`; the run manifest states `legal_corpus_approved=false` and
`embedding_performed=false`.

## Quarantine and quality findings

Quarantine codes for the 1,000-row sample:

- `PARSER_NEEDS_REVIEW`: 532 documents.
- `CHUNK_VALIDATION_NEEDS_REVIEW`: 176 documents.
- `PARSER_REJECTED`: 82 documents.

Frequent parser issue codes include uncertain tables (1,267 occurrences), duplicate article
numbers within scope (189), unresolved quoted-point parent (182), multiple detected scopes
(180), inferred quote boundary before another amendment instruction (128), empty source (82),
and no article detected (61). Issue counts may co-occur within documents and are not accuracy
estimates. Token planning additionally blocked 49 chunks with no safe legal boundary and 13
points whose required context could not fit the model limit.

The exported chunk audit passed with no duplicate chunk IDs, parent/scope mismatch, invalid
source-block ownership, type/eligibility mismatch, production-citation eligibility, tokenizer
revision mismatch, or verified segment over the 256-token limit. This confirms export
consistency only; it is not independent semantic or legal ground truth.

## Runtime and artifacts

The resumed 1,000-row pass took 194.563 seconds: 900 newly parsed documents at 4.63 documents/s
and 1,000 content records scanned at 5.14 records/s. Peak worker process-tree working set was
2,795.4 MiB (the 100-row pass peaked at 1,129.6 MiB). The SQLite checkpoint occupied
163,184,640 bytes. JSONL output sizes were 1,368,550 bytes for documents, 1,004,410 for parent
contexts, 5,726,921 for retrieval chunks, 173,348 for quarantine and zero for errors.

Local evidence is in `backend/.tmp-legal-corpus-v02-final/`:

- `metrics.json`
- `documents.jsonl`
- `parent_contexts.jsonl`
- `retrieval_chunks.jsonl`
- `quarantine.jsonl`
- `errors.jsonl`
- `checkpoint.sqlite`
- `chunk_quality_report.json`
- `run-100.stdout.log`, `run-1000.stdout.log`

The output is a bounded sample, not a full scan. The 2.8 GiB peak is material and should be
profiled on additional samples and larger documents before claiming dataset-scale resource
readiness. The parser accepted 21% of this initial prefix; that rate must not be projected to
the remaining corpus.

## Readiness decision

- **Offline chunk/token planning on sampled documents:** GO for controlled experiments; exact
  source integrity still depends on parser output and no human-approved gold set exists.
- **Full dataset processing:** NO-GO as a validated operation. Streaming, disk-backed joins and
  checkpoint/resume worked on a 1,000-row prefix, but full-corpus throughput, duplicate rates,
  memory and all-document failure rates remain unmeasured.
- **Embedding or production legal index:** NO-GO. This run created no embeddings and wrote no
  database. Legal status, source authenticity, amendments and effective dates require the
  separate legal review gate.

There is also an architecture-record inconsistency: `AGENTS.md` describes the BKAI vector
design as proposed, while `DATABASE.md` / `AI_INTERFACE_CONTRACT.md` label it approved and
attribute that to D-16 even though `DECISION_LOG.md` D-16 is the OCR decision. This implementation
only used the pinned tokenizer for offline size checks and does not resolve that approval
conflict.
