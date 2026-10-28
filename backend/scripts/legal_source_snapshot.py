"""Capture bounded raw HTML snapshots for source-anchored offline review."""

from __future__ import annotations

import argparse
import hashlib
import sqlite3
from pathlib import Path

from app.services.legal_corpus_pipeline import DATASET_ID, _hf_rows, iter_jsonl


def capture_snapshot(
    output: Path,
    *,
    revision: str,
    rows,
    max_documents: int,
) -> int:
    if max_documents < 1 or not revision:
        raise ValueError("A positive bound and pinned revision are required")
    output.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(output) as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute(
            "CREATE TABLE IF NOT EXISTS snapshot_info(key TEXT PRIMARY KEY,value TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS source_snapshots("
            "document_id TEXT PRIMARY KEY,content_row INTEGER NOT NULL,"
            "source_sha256 TEXT NOT NULL,raw_html TEXT NOT NULL)"
        )
        prior = db.execute(
            "SELECT value FROM snapshot_info WHERE key='revision'"
        ).fetchone()
        if prior and prior[0] != revision:
            raise ValueError("Source snapshot revision mismatch; choose a new file")
        db.execute(
            "INSERT OR REPLACE INTO snapshot_info VALUES('revision',?)", (revision,)
        )
        count = 0
        for index, record in enumerate(rows, start=1):
            if index > max_documents:
                break
            if not isinstance(record, dict) or not isinstance(record.get("id"), str):
                raise ValueError(f"Invalid source ID at content row {index}")
            html = record.get("content_html")
            if not isinstance(html, str):
                raise ValueError(f"Invalid source HTML at content row {index}")
            digest = hashlib.sha256(html.encode("utf-8")).hexdigest()
            prior_source = db.execute(
                "SELECT source_sha256 FROM source_snapshots WHERE document_id=?", (record["id"],)
            ).fetchone()
            if prior_source and prior_source[0] != digest:
                raise ValueError(f"Conflicting source ID at content row {index}")
            db.execute(
                "INSERT OR REPLACE INTO source_snapshots VALUES(?,?,?,?)",
                (record["id"], index, digest, html),
            )
            count += 1
            if count % 100 == 0:
                db.commit()
        db.commit()
        return count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("local", "huggingface"), required=True)
    parser.add_argument("--content-file", type=Path)
    parser.add_argument("--dataset", default=DATASET_ID)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--max-documents", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.source == "local":
        if not args.content_file:
            parser.error("Local mode requires --content-file")

        def local_rows():
            for line_number, record, error in iter_jsonl(args.content_file):
                if error:
                    raise ValueError(f"{error} at content line {line_number}")
                yield record

        rows = local_rows()
    else:
        if len(args.revision) != 40 or any(c not in "0123456789abcdef" for c in args.revision):
            parser.error("Hugging Face mode requires a full pinned commit SHA")
        rows = _hf_rows(args.dataset, "content", args.revision)
    count = capture_snapshot(
        args.output, revision=args.revision, rows=rows, max_documents=args.max_documents
    )
    print(f"Captured {count} source rows in {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
