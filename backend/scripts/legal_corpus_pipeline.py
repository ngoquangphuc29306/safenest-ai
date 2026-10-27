"""Run the offline parser/readiness/chunker pipeline over local JSONL or pinned HF data."""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

from app.services.legal_corpus_pipeline import (
    DATASET_ID,
    LegalCorpusPipeline,
    PipelineConfigurationError,
)

SHA_RE = re.compile(r"^[a-f0-9]{40}$")


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("local", "huggingface"), required=True)
    parser.add_argument("--metadata-file", type=Path)
    parser.add_argument("--content-file", type=Path)
    parser.add_argument("--dataset", default=DATASET_ID, help="Hugging Face dataset repo ID")
    parser.add_argument("--revision", help="Required full 40-character commit SHA for Hugging Face mode")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--max-documents", type=int, help="Process a bounded sample; outputs are marked incomplete")
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    if args.source == "huggingface":
        if args.metadata_file or args.content_file:
            parser.error("--metadata-file and --content-file are available only with --source local")
        if not args.revision or not SHA_RE.fullmatch(args.revision):
            parser.error("Hugging Face mode requires --revision with a pinned 40-character lowercase commit SHA")
        revision = args.revision
    else:
        if not args.metadata_file or not args.content_file:
            parser.error("Local mode requires --metadata-file and --content-file")
        if args.revision:
            parser.error("Local mode derives its snapshot revision from the input files")
        revision = "local:" + hashlib.sha256(
            f"{_file_hash(args.metadata_file)}:{_file_hash(args.content_file)}".encode("ascii")
        ).hexdigest()

    try:
        pipeline = LegalCorpusPipeline(
            args.output_dir,
            source=args.source,
            revision=revision,
            dataset_id=args.dataset,
            resume=args.resume,
            max_documents=args.max_documents,
            batch_size=args.batch_size,
        )
        metrics = pipeline.run(metadata_file=args.metadata_file, content_file=args.content_file)
    except PipelineConfigurationError as exc:
        parser.error(str(exc))
    except Exception as exc:
        print(f"Pipeline failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(f"Completed offline pipeline for {metrics['documents_processed']} document(s).")
    print(f"Metrics: {args.output_dir / 'metrics.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
