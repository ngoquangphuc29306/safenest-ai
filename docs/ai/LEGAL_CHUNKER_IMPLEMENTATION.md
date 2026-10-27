# Legal Chunker v0.2.1 and Offline Pipeline

The current implementation is Legal Chunker v0.2.1 / Corpus Pipeline v0.2.1. It creates technical, source-linked chunk artifacts for controlled
experiments. It does not approve a legal corpus, resolve amendment effects, create embeddings,
or write to Supabase.

## Components

- `backend/app/schemas/legal_chunker.py`: versioned Pydantic models for Article parent
  contexts, retrieval chunks, source spans, table structure and unverified embedding segment
  candidates.
- `backend/app/services/legal_chunker.py`: validates Parser v0.4 readiness, builds the AST
  adjacency tree, emits Article parents and clause/article child chunks, preserves preamble,
  headings, unknown text, tables and amendment relations, then validates block ownership and
  provenance.
- `backend/app/services/legal_corpus_pipeline.py`: bounded-memory JSONL/Hugging Face reader,
  SQLite metadata join/checkpoint, per-document quarantine, JSONL exports and metrics.
- `backend/scripts/legal_corpus_pipeline.py`: CLI.

Each source block belongs to exactly one child output. Article parents are separate and may
repeat descendant source text because they are expansion context. Retrieval context is a
separate field from source text. Unresolved prose stays in output with `needs_review`; parser
warnings stop a document before chunking. Amendment instructions and quoted provisions are
separate technical chunks and carry `NOT_VERIFIED_AS_CONSOLIDATED_LAW`; no production legal
status is inferred.

## Run local JSONL

Each line in metadata JSONL must have a string `id`; content JSONL must have a string `id` and
`content_html`. Rows are joined by `id`, not line position. The files are scanned with bounded
line reads. A disk-backed SQLite preflight detects duplicate/conflicting content IDs and a
second streaming pass processes one HTML record at a time.

```powershell
cd backend
$env:PYTHON_DOTENV_DISABLED='1'
..\.venv\Scripts\python.exe -m scripts.legal_corpus_pipeline `
  --source local `
  --metadata-file path/to/metadata.jsonl `
  --content-file path/to/content.jsonl `
  --output-dir .tmp/legal-corpus-run `
  --max-documents 100
```

The local revision is derived from both input file hashes. `--max-documents` is sample mode;
the manifest marks the source scan incomplete. Re-running the same input and output requires
`--resume`. Changed input hashes require a new output directory. For a completed same-revision
run, resume skips unchanged document/source/metadata hashes. Failed document records are retried.

## Run pinned Hugging Face data

The adapter targets the current `metadata` and `content` configs, both split `data`, and joins
string `id` keys. It does not read legacy text-only configs or the relationships config. The
current dataset card reports metadata/content row counts that differ, and explicitly documents
the `id` join and rows without HTML; those cases are expected and surfaced by the pipeline.

Install the optional `datasets` package in the dedicated pipeline environment. It is not an API
runtime dependency and is not installed in the current repository virtualenv. Use a full 40
character commit SHA from the dataset revision you reviewed:

```powershell
..\.venv\Scripts\python.exe -m scripts.legal_corpus_pipeline `
  --source huggingface `
  --dataset th1nhng0/vietnamese-legal-documents `
  --revision 8977887f17be2defae4c5171d55562e1cde7d695 `
  --output-dir .tmp/legal-corpus-run `
  --max-documents 100
```

The reader streams each config and uses SQLite to store metadata and content-ID/hash
preflight records; it never builds an in-memory join dictionary. A full scan streams content
twice to identify conflicting duplicate IDs before parsing. Checkpoint commits happen per
document. A changed revision is rejected on resume so output from different snapshots cannot
mix.

## Outputs

```text
run_manifest.json
documents.jsonl
parent_contexts.jsonl
retrieval_chunks.jsonl
quarantine.jsonl
errors.jsonl
metrics.json
checkpoint.sqlite
```

The SQLite transaction is the resumable source of truth. JSONL files are written to temporary
files and atomically replaced. The manifest is removed before export and written last, so its
presence indicates that the export set completed. Do not consume an output directory without
`run_manifest.json`.

Metrics distinguish parser accepted/review/rejected, chunked/review/rejected, duplicate and
missing joins, quarantine and errors, counts, current-run parsed-document and content-row
throughput, and per-JSONL output sizes. Error/quarantine
records contain identifiers and codes, never full HTML or source text. Legal text appears only
in the explicit chunk/parent outputs.

## Embedding boundary

By default each retrieval chunk has an unverified candidate with `token_count=null` and
`approved_for_embedding=false`. The optional pinned tokenizer path uses the BKAI model revision
and PyVi word segmentation, then splits only oversized clauses at parser-provided point
boundaries while repeating source-linked article/clause context. It includes special tokens in
the count, does not truncate, and marks an oversized unit with no safe boundary for review.
Logical source chunks and parent contexts remain intact. An experimental embedding eligibility
does not grant production citation eligibility or legal corpus approval.

Install the isolated optional dependencies with `pip install -r requirements-legal-corpus.txt`
and run the CLI with `--verify-embedding-inputs`. The default model revision is a pinned SHA;
override it only with a reviewed full commit SHA. This tokenizer path does not load model weights
or create embeddings.

`--verify-embedding-inputs` runs pinned PyVi + PhoBERT token counting and stores exact prepared
segment candidates. Only structurally accepted Article/Clause/Table chunks may become
`eligible_for_experimental_embedding`; preambles are context-only, amendments/quotes are
blocked, and production citation eligibility is always false. An oversized clause is split only
at parser-provided Points with Article/Clause source context. If that is not token-safe, it is
quarantined for review without changing the logical chunk.

Each bounded sample run also writes `metrics_sample_<N>.json`; later resume runs preserve prior
sample-size snapshots. `scripts.legal_chunk_quality_report` audits IDs, parent scopes, source
block ownership, chunk-type eligibility and verified token limits. This checks export
integrity, not parser accuracy, legal validity or semantic correctness. See
[`LEGAL_CORPUS_PIPELINE_V02_REPORT.md`](LEGAL_CORPUS_PIPELINE_V02_REPORT.md) for the pinned
100/1,000-record Hugging Face trial and its measured limits.

Before embeddings, pin the approved BKAI model revision, its tokenizer, Vietnamese word
segmenter and preprocessing version; implement verified segmentation/counting including special
tokens; ensure every final input is at most 256 tokens; benchmark semantic integrity; then
obtain the independent legal-corpus approval and production status policy. This implementation
does not assert legal status or current force.

## Current evidence and limits

The offline CLI was run on all 20 checked-in parser HTML fixtures with matching synthetic
metadata IDs. Result: 20 joined and parsed; 6 documents chunked, 13 quarantined for review,
1 parser-rejected; 23 parent contexts and 33 child chunks; all 33 token counts remain
unverified. This is fixture evidence only, not a dataset-wide benchmark or human accuracy
assessment. The latest complete local fixture run took 0.86 seconds in the current local
environment.

Hugging Face mode is implemented against the published schema but has not been run end-to-end:
the optional `datasets` library is absent from the current `.venv`, and no source revision was
downloaded. The dataset's relationship edges are not consumed by this chunking pass. The current
20-document fixture batch is small; larger-scale throughput, storage requirements and restart
behavior across an actual remote stream still require an operational run.

No output under `.tmp/` or other generated corpus artifacts should be committed.
