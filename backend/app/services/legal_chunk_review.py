"""Read-only inspector access and durable independent review append."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from app.schemas.legal_chunk_review import LocalChunkReview


def _readonly_db(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(path)
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def list_documents(checkpoint: Path, *, status: str | None = None) -> list[tuple[str, str]]:
    with _readonly_db(checkpoint) as db:
        if status and status != "all":
            return db.execute(
                "SELECT document_id,status FROM document_runs WHERE status=? ORDER BY document_id",
                (status,),
            ).fetchall()
        return db.execute(
            "SELECT document_id,status FROM document_runs ORDER BY document_id"
        ).fetchall()


def load_inspection(checkpoint: Path, source_db: Path, document_id: str) -> dict[str, Any]:
    with _readonly_db(checkpoint) as db:
        row = db.execute(
            "SELECT source_sha256,status,document_json FROM document_runs WHERE document_id=?",
            (document_id,),
        ).fetchone()
        if row is None:
            raise KeyError(document_id)
        parents = [
            json.loads(item[0])
            for item in db.execute(
                "SELECT payload FROM parent_rows WHERE document_id=? ORDER BY parent_id",
                (document_id,),
            )
        ]
        chunks = [
            json.loads(item[0])
            for item in db.execute(
                "SELECT payload FROM chunk_rows WHERE document_id=? ORDER BY chunk_id",
                (document_id,),
            )
        ]
        quarantine = [
            json.loads(item[0])
            for item in db.execute(
                "SELECT payload FROM quarantine WHERE document_id=? ORDER BY code",
                (document_id,),
            )
        ]
    with _readonly_db(source_db) as db:
        source = db.execute(
            "SELECT source_sha256,raw_html FROM source_snapshots WHERE document_id=?",
            (document_id,),
        ).fetchone()
    if source is None:
        raise KeyError(f"No raw source snapshot for {document_id}")
    source_hash = hashlib.sha256(source[1].encode("utf-8")).hexdigest()
    if source_hash != row[0] or source_hash != source[0]:
        raise ValueError("Source hash does not match checkpoint and snapshot")
    return {
        "document": json.loads(row[2]),
        "status": row[1],
        "raw_html": source[1],
        "source_sha256": source_hash,
        "parents": parents,
        "chunks": chunks,
        "quarantine": quarantine,
    }


def verify_chunk_spans(canonical_text: str, chunk: dict[str, Any]) -> bool:
    spans = chunk.get("source_spans", [])
    indexes = chunk.get("source_block_indices", [])
    if not isinstance(indexes, list) or not isinstance(spans, list) or any(
        not isinstance(span, dict) for span in spans
    ):
        return False
    if indexes != [span.get("block_index") for span in spans]:
        return False
    try:
        if any(
            not (0 <= span["start"] <= span["end"] <= len(canonical_text))
            for span in spans
        ):
            return False
        text = "\n\n".join(canonical_text[span["start"] : span["end"]] for span in spans)
    except (KeyError, TypeError):
        return False
    return text == chunk.get("source_text")


def append_review(path: Path, review: LocalChunkReview) -> None:
    """Append one observation and fsync it; no approval field exists in this schema."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(review.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
    encoded = (payload + "\n").encode("utf-8")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        written = os.write(descriptor, encoded)
        if written != len(encoded):
            raise OSError("Incomplete review write")
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
