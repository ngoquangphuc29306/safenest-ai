"""Bounded-memory, disk-backed offline ingestion and chunk export pipeline."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from collections import Counter
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from app.schemas.legal_chunker import CHUNKER_VERSION, ChunkValidationStatus
from app.schemas.legal_parser import LegalHtmlSource, ParsedLegalDocument, ParserStatus
from app.services.legal_chunker import LegalChunker
from app.services.legal_parser import LegalHtmlParser, LegalParserLimits
from app.services.legal_parser_readiness import audit_document

DATASET_ID = "th1nhng0/vietnamese-legal-documents"
MAX_JSONL_LINE_BYTES = 32 * 1024 * 1024
MAX_METADATA_RECORD_BYTES = 2 * 1024 * 1024
PIPELINE_VERSION = "legal-corpus-pipeline-v0.2.1"


class PipelineConfigurationError(ValueError):
    pass


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _fingerprint(config: dict[str, str]) -> str:
    return _sha256_text(_canonical_json(config))


def iter_jsonl(path: Path, *, max_line_bytes: int = MAX_JSONL_LINE_BYTES) -> Iterator[tuple[int, Any | None, str | None]]:
    """Yield bounded JSONL records; oversized/malformed rows are reported and skipped."""
    with path.open("rb") as stream:
        line_number = 0
        while True:
            raw = stream.readline(max_line_bytes + 1)
            if not raw:
                return
            line_number += 1
            if len(raw) > max_line_bytes:
                while raw and not raw.endswith(b"\n"):
                    raw = stream.readline(64 * 1024)
                yield line_number, None, "JSONL_LINE_TOO_LARGE"
                continue
            try:
                yield line_number, json.loads(raw), None
            except (json.JSONDecodeError, UnicodeDecodeError):
                yield line_number, None, "INVALID_JSONL"


def _local_rows(path: Path, *, max_rows: int | None = None) -> Iterator[tuple[int, Any | None, str | None]]:
    count = 0
    for item in iter_jsonl(path):
        yield item
        if item[1] is not None:
            count += 1
            if max_rows is not None and count >= max_rows:
                return


def _hf_rows(dataset: str, config: str, revision: str) -> Iterable[dict[str, Any]]:
    try:
        from datasets import load_dataset
    except ImportError as exc:
        raise PipelineConfigurationError(
            "Hugging Face mode requires the optional `datasets` package; install it in the pipeline environment."
        ) from exc
    return load_dataset(dataset, config, split="data", revision=revision, streaming=True)


def _row_id(record: Any) -> str | None:
    if not isinstance(record, dict):
        return None
    identifier = record.get("id")
    return identifier if isinstance(identifier, str) and identifier.strip() else None


def _metadata_payload(record: dict[str, Any]) -> str | None:
    payload = _canonical_json(record)
    if len(payload.encode("utf-8")) > MAX_METADATA_RECORD_BYTES:
        return None
    return payload


def _atomic_json(path: Path, payload: Any) -> None:
    temp = path.with_name(path.name + ".tmp")
    try:
        with temp.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def _export_query(db: sqlite3.Connection, sql: str, output: Path) -> None:
    temp = output.with_name(output.name + ".tmp")
    try:
        with temp.open("w", encoding="utf-8", newline="\n") as stream:
            for (payload,) in db.execute(sql):
                stream.write(payload)
                stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, output)
    finally:
        if temp.exists():
            temp.unlink()


class LegalCorpusPipeline:
    """SQLite-backed join, parser/readiness/chunker execution and resumable export."""

    def __init__(
        self,
        output_dir: Path,
        *,
        source: str,
        revision: str,
        dataset_id: str = DATASET_ID,
        resume: bool = False,
        max_documents: int | None = None,
        batch_size: int = 100,
        parser_limits: LegalParserLimits | None = None,
        embedding_preprocessor: Any | None = None,
    ) -> None:
        if source not in {"local", "huggingface"}:
            raise PipelineConfigurationError("source must be local or huggingface")
        if not revision.strip():
            raise PipelineConfigurationError("A source revision or local snapshot fingerprint is required.")
        if max_documents is not None and max_documents < 1:
            raise PipelineConfigurationError("max_documents must be positive")
        if batch_size < 1:
            raise PipelineConfigurationError("batch_size must be positive")
        self.output_dir = output_dir
        self.source = source
        self.revision = revision
        self.dataset_id = dataset_id
        self.resume = resume
        self.max_documents = max_documents
        self.batch_size = batch_size
        self.parser = LegalHtmlParser(parser_limits or LegalParserLimits())
        self.chunker = LegalChunker()
        self.embedding_preprocessor = embedding_preprocessor
        if embedding_preprocessor is None:
            embedding_config = {"embedding_preprocessing": "not_run"}
        else:
            embedding_config = {
                "embedding_model": embedding_preprocessor.tokenizer_id,
                "embedding_model_revision": embedding_preprocessor.model_revision,
                "segmenter_id": embedding_preprocessor.segmenter_id,
                "segmenter_version": embedding_preprocessor.segmenter_version,
                "preprocessing_version": embedding_preprocessor.preprocessing_version,
            }
        self.pipeline_fingerprint = _fingerprint(
            {
                "pipeline": PIPELINE_VERSION,
                "dataset": self.dataset_id if source == "huggingface" else "local-jsonl",
                "revision": revision,
                "parser": "legal-html-evaluation-v0.4",
                "chunker": CHUNKER_VERSION,
                **embedding_config,
            }
        )

    def run(
        self,
        *,
        metadata_file: Path | None = None,
        content_file: Path | None = None,
    ) -> dict[str, Any]:
        self._validate_sources(metadata_file, content_file)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        db_path = self.output_dir / "checkpoint.sqlite"
        existed = db_path.exists()
        if existed and not self.resume:
            raise PipelineConfigurationError("Output checkpoint exists; pass --resume or choose a new output directory.")
        if not existed and self.resume:
            raise PipelineConfigurationError("Cannot resume: checkpoint.sqlite does not exist.")
        if not existed and any(self.output_dir.glob("*.jsonl")):
            raise PipelineConfigurationError("Output JSONL exists without a checkpoint; choose a new output directory.")

        started = time.monotonic()
        db = sqlite3.connect(db_path)
        try:
            self._initialize(db)
            self._check_run_identity(db)
            db.execute("DELETE FROM metadata")
            db.execute("DELETE FROM metadata_conflicts")
            db.execute("DELETE FROM run_info WHERE key='metadata_loaded'")
            db.commit()
            counts = {"metadata_rows_read": self._load_metadata(db, metadata_file)}
            content_rows, duplicate_identical, duplicate_conflicts = self._preflight_content(
                db, content_file
            )
            counts.update(self._process_content(db, content_file))
            if self.max_documents is None:
                self._quarantine_missing_content(db)
            counts["content_rows_scanned"] = content_rows
            counts["identical_duplicate_content_rows"] = duplicate_identical
            counts["conflicting_duplicate_content_ids"] = duplicate_conflicts
            counts["metadata_conflicting_ids"] = db.execute(
                "SELECT COUNT(*) FROM metadata_conflicts"
            ).fetchone()[0]
            counts["metadata_without_content"] = (
                self._count_metadata_without_content(db) if self.max_documents is None else None
            )
            counts["metadata_rows"] = db.execute("SELECT COUNT(*) FROM metadata").fetchone()[0]
            counts["content_without_metadata"] = db.execute(
                "SELECT COUNT(*) FROM content_without_metadata"
            ).fetchone()[0]
            counts["dataset_scan_complete"] = self.max_documents is None
            counts["documents_processed"] = db.execute("SELECT COUNT(*) FROM document_runs").fetchone()[0]
            counts["joined_records"] = db.execute(
                """SELECT COUNT(*) FROM content_seen c JOIN metadata m USING(document_id)
                LEFT JOIN content_conflicts cc USING(document_id)
                LEFT JOIN metadata_conflicts mc USING(document_id)
                WHERE cc.document_id IS NULL AND mc.document_id IS NULL"""
            ).fetchone()[0]
            status_counts = dict(db.execute(
                "SELECT status,COUNT(*) FROM document_runs GROUP BY status ORDER BY status"
            ).fetchall())
            counts["status_counts"] = status_counts
            counts["parsed_this_run"] = counts.pop("parsed", 0)
            counts["documents_parsed"] = sum(status_counts.values())
            counts["documents_accepted"] = status_counts.get("chunked", 0)
            counts["documents_needs_review"] = status_counts.get("needs_review", 0) + status_counts.get("chunk_needs_review", 0)
            counts["documents_rejected"] = status_counts.get("rejected", 0)
            counts["documents_chunked"] = db.execute(
                "SELECT COUNT(*) FROM document_runs WHERE status='chunked'"
            ).fetchone()[0]
            counts["parent_contexts"] = db.execute("SELECT COUNT(*) FROM parent_rows").fetchone()[0]
            counts["retrieval_chunks"] = db.execute("SELECT COUNT(*) FROM chunk_rows").fetchone()[0]
            counts["quarantined_documents"] = db.execute("SELECT COUNT(DISTINCT document_id) FROM quarantine").fetchone()[0]
            counts["error_count"] = db.execute("SELECT COUNT(*) FROM errors").fetchone()[0]
            token_counts = self._embedding_counts(db)
            counts.update(token_counts)
            counts["legal_corpus_approved"] = False
            counts["embedding_performed"] = False
            counts["elapsed_seconds"] = round(time.monotonic() - started, 3)
            counts["documents_parsed_this_run_per_second"] = round(
                counts["parsed_this_run"] / max(counts["elapsed_seconds"], 0.001), 2
            )
            counts["content_records_per_second"] = round(
                counts["content_rows_scanned"] / max(counts["elapsed_seconds"], 0.001), 2
            )
            counts["batches"] = (counts["content_rows_scanned"] + self.batch_size - 1) // self.batch_size
            self._export(db, counts)
            return counts
        finally:
            db.close()

    def _validate_sources(self, metadata_file: Path | None, content_file: Path | None) -> None:
        if self.source == "local":
            if metadata_file is None or content_file is None:
                raise PipelineConfigurationError("local source requires metadata_file and content_file")
            if not metadata_file.is_file() or not content_file.is_file():
                raise PipelineConfigurationError("Local metadata/content JSONL file does not exist.")
        elif metadata_file is not None or content_file is not None:
            raise PipelineConfigurationError("Hugging Face source does not accept local input files.")

    @staticmethod
    def _initialize(db: sqlite3.Connection) -> None:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS run_info (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS metadata (
                document_id TEXT PRIMARY KEY, payload TEXT NOT NULL, row_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS metadata_conflicts (
                document_id TEXT PRIMARY KEY, first_hash TEXT NOT NULL, conflicting_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS content_seen (
                document_id TEXT PRIMARY KEY, content_hash TEXT NOT NULL, row_number INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS content_conflicts (
                document_id TEXT PRIMARY KEY, first_hash TEXT NOT NULL, conflicting_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS content_without_metadata (document_id TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS document_runs (
                document_id TEXT PRIMARY KEY, source_sha256 TEXT NOT NULL,
                metadata_hash TEXT NOT NULL, pipeline_fingerprint TEXT NOT NULL, status TEXT NOT NULL,
                document_json TEXT NOT NULL, parent_count INTEGER NOT NULL, chunk_count INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS parent_rows (
                parent_id TEXT PRIMARY KEY, document_id TEXT NOT NULL, payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chunk_rows (
                chunk_id TEXT PRIMARY KEY, document_id TEXT NOT NULL, payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS quarantine (
                document_id TEXT NOT NULL, code TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(document_id, code)
            );
            CREATE TABLE IF NOT EXISTS errors (
                error_id TEXT PRIMARY KEY, stage TEXT NOT NULL, document_id TEXT,
                code TEXT NOT NULL, detail TEXT NOT NULL
            );
            """
        )
        db.commit()

    def _check_run_identity(self, db: sqlite3.Connection) -> None:
        existing = db.execute("SELECT value FROM run_info WHERE key='pipeline_fingerprint'").fetchone()
        if existing and existing[0] != self.pipeline_fingerprint:
            raise PipelineConfigurationError(
                "Checkpoint source revision or pipeline version differs; use a new output directory."
            )
        db.execute(
            "INSERT OR REPLACE INTO run_info(key,value) VALUES('pipeline_fingerprint',?)",
            (self.pipeline_fingerprint,),
        )
        db.execute("INSERT OR REPLACE INTO run_info(key,value) VALUES('revision',?)", (self.revision,))
        db.execute("INSERT OR REPLACE INTO run_info(key,value) VALUES('source',?)", (self.source,))
        db.commit()

    def _metadata_rows(self, path: Path | None) -> Iterator[tuple[int, Any | None, str | None]]:
        if self.source == "local":
            assert path is not None
            yield from iter_jsonl(path)
            return
        for index, row in enumerate(_hf_rows(self.dataset_id, "metadata", self.revision), start=1):
            yield index, row, None

    def _content_rows(self, path: Path | None) -> Iterator[tuple[int, Any | None, str | None]]:
        if self.source == "local":
            assert path is not None
            yield from _local_rows(path, max_rows=self.max_documents)
            return
        rows = _hf_rows(self.dataset_id, "content", self.revision)
        for index, row in enumerate(rows, start=1):
            yield index, row, None
            if self.max_documents is not None and index >= self.max_documents:
                return

    def _load_metadata(self, db: sqlite3.Connection, path: Path | None) -> int:
        pending = 0
        rows_read = 0
        for line_number, record, error in self._metadata_rows(path):
            rows_read += 1
            if error:
                self._record_error(db, "metadata", None, error, f"line={line_number}")
                continue
            document_id = _row_id(record)
            if document_id is None or not isinstance(record, dict):
                self._record_error(db, "metadata", None, "INVALID_METADATA_ID", f"line={line_number}")
                continue
            payload = _metadata_payload(record)
            if payload is None:
                self._record_error(db, "metadata", document_id, "METADATA_ROW_TOO_LARGE", f"line={line_number}")
                continue
            row_hash = _sha256_text(payload)
            existing = db.execute(
                "SELECT row_hash FROM metadata WHERE document_id=?", (document_id,)
            ).fetchone()
            if existing is None:
                db.execute("INSERT INTO metadata VALUES(?,?,?)", (document_id, payload, row_hash))
            elif existing[0] != row_hash:
                db.execute(
                    "INSERT OR REPLACE INTO metadata_conflicts VALUES(?,?,?)",
                    (document_id, existing[0], row_hash),
                )
            pending += 1
            if pending % self.batch_size == 0:
                db.commit()
        db.commit()
        db.execute("INSERT OR REPLACE INTO run_info(key,value) VALUES('metadata_loaded','1')")
        db.commit()
        return rows_read

    def _preflight_content(
        self, db: sqlite3.Connection, path: Path | None
    ) -> tuple[int, int, int]:
        db.execute("DELETE FROM content_seen")
        db.execute("DELETE FROM content_conflicts")
        db.execute("DELETE FROM content_without_metadata")
        total = identical = conflicts = 0
        for line_number, record, error in self._content_rows(path):
            total += 1
            if error:
                self._record_error(db, "content_preflight", None, error, f"line={line_number}")
                continue
            document_id = _row_id(record)
            if document_id is None or not isinstance(record, dict):
                self._record_error(db, "content_preflight", None, "INVALID_CONTENT_ID", f"line={line_number}")
                continue
            content = record.get("content_html")
            if not isinstance(content, str):
                self._record_error(db, "content_preflight", document_id, "INVALID_CONTENT_HTML", f"line={line_number}")
                continue
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            existing = db.execute(
                "SELECT content_hash,row_number FROM content_seen WHERE document_id=?", (document_id,)
            ).fetchone()
            if existing is None:
                db.execute("INSERT INTO content_seen VALUES(?,?,?)", (document_id, content_hash, line_number))
            elif existing[0] == content_hash:
                identical += 1
            else:
                conflicts += 1
                db.execute(
                    "INSERT OR REPLACE INTO content_conflicts VALUES(?,?,?)",
                    (document_id, existing[0], content_hash),
                )
            if db.execute("SELECT 1 FROM metadata WHERE document_id=?", (document_id,)).fetchone() is None:
                db.execute("INSERT OR IGNORE INTO content_without_metadata VALUES(?)", (document_id,))
            if total % self.batch_size == 0:
                db.commit()
        db.commit()
        conflict_ids = db.execute("SELECT COUNT(*) FROM content_conflicts").fetchone()[0]
        return total, identical, conflict_ids

    def _process_content(self, db: sqlite3.Connection, path: Path | None) -> dict[str, int]:
        counts = Counter()
        batch_records = 0
        for line_number, record, input_error in self._content_rows(path):
            counts["content_rows_processed"] += 1
            batch_records += 1
            if input_error:
                self._record_error(db, "content", None, input_error, f"line={line_number}")
                counts["quarantined"] += 1
                continue
            document_id = _row_id(record)
            if document_id is None or not isinstance(record, dict):
                self._record_error(db, "content", None, "INVALID_CONTENT_ID", f"line={line_number}")
                counts["quarantined"] += 1
                continue
            content = record.get("content_html")
            if not isinstance(content, str):
                self._delete_document_output(db, document_id)
                self._quarantine(db, document_id, "INVALID_CONTENT_HTML", {"line": line_number})
                self._record_error(db, "content", document_id, "INVALID_CONTENT_HTML", f"line={line_number}")
                counts["quarantined"] += 1
                continue
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            first = db.execute(
                "SELECT content_hash,row_number FROM content_seen WHERE document_id=?", (document_id,)
            ).fetchone()
            if first is None or first[1] != line_number:
                continue
            conflict = db.execute(
                "SELECT 1 FROM content_conflicts WHERE document_id=?", (document_id,)
            ).fetchone()
            if conflict:
                self._delete_document_output(db, document_id)
                self._quarantine(db, document_id, "CONFLICTING_DUPLICATE_CONTENT_ID", {"source_sha256": content_hash})
                counts["quarantined"] += 1
                continue
            metadata_row = db.execute(
                "SELECT payload FROM metadata WHERE document_id=?", (document_id,)
            ).fetchone()
            if metadata_row is None:
                self._delete_document_output(db, document_id)
                self._quarantine(db, document_id, "CONTENT_WITHOUT_METADATA", {"source_sha256": content_hash})
                counts["quarantined"] += 1
                continue
            if db.execute("SELECT 1 FROM metadata_conflicts WHERE document_id=?", (document_id,)).fetchone():
                self._delete_document_output(db, document_id)
                self._quarantine(db, document_id, "CONFLICTING_DUPLICATE_METADATA_ID", {"source_sha256": content_hash})
                counts["quarantined"] += 1
                continue
            prior = db.execute(
                "SELECT source_sha256,metadata_hash,pipeline_fingerprint,status FROM document_runs WHERE document_id=?",
                (document_id,),
            ).fetchone()
            metadata_hash = db.execute(
                "SELECT row_hash FROM metadata WHERE document_id=?", (document_id,)
            ).fetchone()[0]
            if prior == (content_hash, metadata_hash, self.pipeline_fingerprint, "failed"):
                self._delete_document_output(db, document_id)
                prior = None
            if prior is not None and prior[:3] == (content_hash, metadata_hash, self.pipeline_fingerprint):
                counts["checkpoint_skipped"] += 1
                continue
            counts["parsed"] += 1
            metadata = json.loads(metadata_row[0])
            try:
                parsed = self.parser.parse(
                    LegalHtmlSource(
                        document_id=document_id,
                        raw_html=content.encode("utf-8"),
                        origin=(self.dataset_id if self.source == "huggingface" else "local_jsonl"),
                        dataset_revision=self.revision,
                        metadata_id=document_id,
                    )
                )
                readiness = audit_document(parsed)
                if parsed.status is ParserStatus.REJECTED:
                    self._save_document(db, document_id, content_hash, metadata_hash, "rejected", metadata, parsed, None)
                    self._quarantine(
                        db, document_id, "PARSER_REJECTED",
                        {"source_sha256": content_hash, "codes": [issue.code for issue in parsed.issues]},
                    )
                    counts["rejected"] += 1
                elif not readiness["ready_for_experimental_chunking"]:
                    codes = [item["code"] for item in readiness["blocking_errors"]]
                    codes.extend(item["code"] for item in readiness["warnings"])
                    self._save_document(db, document_id, content_hash, metadata_hash, "needs_review", metadata, parsed, None)
                    self._quarantine(db, document_id, "PARSER_NEEDS_REVIEW", {"codes": codes, "source_sha256": content_hash})
                    counts["needs_review"] += 1
                else:
                    chunked = self.chunker.chunk(parsed, corpus_revision=self.revision)
                    if self.embedding_preprocessor is not None:
                        from app.services.legal_embedding_segments import apply_embedding_plans

                        chunked = apply_embedding_plans(
                            parsed,
                            chunked,
                            self.embedding_preprocessor,
                        )
                    if chunked.validation_status is not ChunkValidationStatus.VALID_FOR_OFFLINE_EXPERIMENT:
                        self._save_document(db, document_id, content_hash, metadata_hash, "chunk_needs_review", metadata, parsed, None)
                        self._quarantine(db, document_id, "CHUNK_VALIDATION_NEEDS_REVIEW", {"codes": chunked.validation_codes})
                        counts["needs_review"] += 1
                    else:
                        self._save_document(db, document_id, content_hash, metadata_hash, "chunked", metadata, parsed, chunked)
                        counts["chunked"] += 1
            except Exception as exc:
                self._save_failed_document(db, document_id, content_hash, metadata_hash, metadata)
                self._quarantine(db, document_id, "DOCUMENT_PROCESSING_FAILED", {"source_sha256": content_hash})
                self._record_error(db, "document", document_id, type(exc).__name__, "See error code; source content omitted.")
                counts["failed"] += 1
            db.commit()
            if batch_records % self.batch_size == 0:
                print(_canonical_json({"event": "batch", "content_rows": batch_records}))
        db.commit()
        return dict(counts)

    def _save_document(
        self,
        db: sqlite3.Connection,
        document_id: str,
        source_hash: str,
        metadata_hash: str,
        status: str,
        metadata: dict[str, Any],
        parsed: ParsedLegalDocument,
        chunked: Any | None,
    ) -> None:
        self._delete_document_output(db, document_id)
        doc_payload = {
            "document_id": document_id,
            "source_sha256": source_hash,
            "dataset_revision": self.revision,
            "metadata_provenance": {"origin": self.source, "dataset": self.dataset_id if self.source == "huggingface" else None},
            "metadata": metadata,
            "metadata_status": "OBSERVED_UNVERIFIED",
            "legal_status": "unverified",
            "parser_version": parsed.parser_version,
            "serializer_version": parsed.serializer_version,
            "parser_status": parsed.status.value,
            "pipeline_status": status,
            "block_count": len(parsed.blocks),
            "node_count": len(parsed.nodes),
            "chunk_count": len(chunked.retrieval_chunks) if chunked else 0,
            "parent_context_count": len(chunked.parent_contexts) if chunked else 0,
            "content_fidelity_verified": False,
            "legal_corpus_approved": False,
        }
        parents = chunked.parent_contexts if chunked else []
        chunks = chunked.retrieval_chunks if chunked else []
        db.execute(
            "INSERT OR REPLACE INTO document_runs VALUES(?,?,?,?,?,?,?,?)",
            (document_id, source_hash, metadata_hash, self.pipeline_fingerprint, status, _canonical_json(doc_payload), len(parents), len(chunks)),
        )
        db.executemany(
            "INSERT INTO parent_rows VALUES(?,?,?)",
            [(parent.parent_context_id, document_id, _canonical_json(parent.model_dump(mode="json"))) for parent in parents],
        )
        db.executemany(
            "INSERT INTO chunk_rows VALUES(?,?,?)",
            [(chunk.chunk_id, document_id, _canonical_json(chunk.model_dump(mode="json"))) for chunk in chunks],
        )

    def _save_failed_document(self, db: sqlite3.Connection, document_id: str, source_hash: str, metadata_hash: str, metadata: dict[str, Any]) -> None:
        self._delete_document_output(db, document_id)
        db.execute(
            "INSERT OR REPLACE INTO document_runs VALUES(?,?,?,?,?,?,?,?)",
            (
                document_id,
                source_hash,
                metadata_hash,
                self.pipeline_fingerprint,
                "failed",
                _canonical_json(
                    {
                        "document_id": document_id,
                        "source_sha256": source_hash,
                        "dataset_revision": self.revision,
                        "metadata_provenance": {"origin": self.source, "dataset": self.dataset_id if self.source == "huggingface" else None},
                        "metadata": metadata,
                        "metadata_status": "OBSERVED_UNVERIFIED",
                        "legal_status": "unverified",
                        "pipeline_status": "failed",
                        "legal_corpus_approved": False,
                    }
                ),
                0,
                0,
            ),
        )

    @staticmethod
    def _delete_document_output(db: sqlite3.Connection, document_id: str) -> None:
        db.execute("DELETE FROM parent_rows WHERE document_id=?", (document_id,))
        db.execute("DELETE FROM chunk_rows WHERE document_id=?", (document_id,))
        db.execute("DELETE FROM document_runs WHERE document_id=?", (document_id,))
        db.execute("DELETE FROM quarantine WHERE document_id=?", (document_id,))
        db.execute("DELETE FROM errors WHERE document_id=?", (document_id,))

    @staticmethod
    def _quarantine(db: sqlite3.Connection, document_id: str, code: str, payload: dict[str, Any]) -> None:
        safe_payload = {key: value for key, value in payload.items() if key not in {"content_html", "raw_html", "source_text"}}
        db.execute(
            "INSERT OR REPLACE INTO quarantine VALUES(?,?,?)",
            (document_id, code, _canonical_json({"document_id": document_id, "code": code, **safe_payload})),
        )

    @staticmethod
    def _record_error(db: sqlite3.Connection, stage: str, document_id: str | None, code: str, detail: str) -> None:
        error_id = _sha256_text(f"{stage}\0{document_id or ''}\0{code}\0{detail}")
        db.execute(
            "INSERT OR IGNORE INTO errors VALUES(?,?,?,?,?)",
            (error_id, stage, document_id, code, detail[:500]),
        )

    @staticmethod
    def _count_metadata_without_content(db: sqlite3.Connection) -> int:
        return db.execute(
            "SELECT COUNT(*) FROM metadata m LEFT JOIN content_seen c ON c.document_id=m.document_id WHERE c.document_id IS NULL"
        ).fetchone()[0]

    @staticmethod
    def _embedding_counts(db: sqlite3.Connection) -> dict[str, int]:
        unverified = verified = candidate_count = eligible = 0
        for (payload,) in db.execute("SELECT payload FROM chunk_rows"):
            chunk = json.loads(payload)
            candidate_count += len(chunk.get("embedding_segment_candidates", []))
            if chunk.get("token_count_status") == "TOKEN_COUNT_UNVERIFIED":
                unverified += 1
            elif chunk.get("token_count_status") == "VERIFIED":
                verified += 1
            if chunk.get("embedding_eligibility") == "eligible_for_experimental_embedding":
                eligible += 1
        return {
            "chunks_token_count_unverified": unverified,
            "chunks_token_count_verified": verified,
            "embedding_segment_candidates": candidate_count,
            "chunks_eligible_for_experimental_embedding": eligible,
        }

    @staticmethod
    def _quarantine_missing_content(db: sqlite3.Connection) -> None:
        db.execute(
            """INSERT OR REPLACE INTO quarantine(document_id,code,payload)
            SELECT m.document_id,'METADATA_WITHOUT_CONTENT',
                json_object('document_id',m.document_id,'code','METADATA_WITHOUT_CONTENT')
            FROM metadata m LEFT JOIN content_seen c ON c.document_id=m.document_id
            WHERE c.document_id IS NULL"""
        )

    def _export(self, db: sqlite3.Connection, counts: dict[str, Any]) -> None:
        manifest_path = self.output_dir / "run_manifest.json"
        manifest_path.unlink(missing_ok=True)
        _export_query(db, "SELECT document_json FROM document_runs ORDER BY document_id", self.output_dir / "documents.jsonl")
        _export_query(db, "SELECT payload FROM parent_rows ORDER BY document_id,parent_id", self.output_dir / "parent_contexts.jsonl")
        _export_query(db, "SELECT payload FROM chunk_rows ORDER BY document_id,chunk_id", self.output_dir / "retrieval_chunks.jsonl")
        _export_query(db, "SELECT payload FROM quarantine ORDER BY document_id,code", self.output_dir / "quarantine.jsonl")
        _export_query(
            db,
            "SELECT json_object('stage',stage,'document_id',document_id,'code',code,'detail',detail) FROM errors ORDER BY stage,document_id,code,error_id",
            self.output_dir / "errors.jsonl",
        )
        counts["error_distribution"] = {
            row[0]: row[1]
            for row in db.execute("SELECT code,COUNT(*) FROM errors GROUP BY code ORDER BY code")
        }
        counts["quarantine_distribution"] = {
            row[0]: row[1]
            for row in db.execute("SELECT code,COUNT(*) FROM quarantine GROUP BY code ORDER BY code")
        }
        jsonl_output_bytes = {
            path.name: path.stat().st_size
            for path in self.output_dir.glob("*.jsonl")
        }
        counts["jsonl_output_bytes"] = jsonl_output_bytes
        counts["source"] = self.source
        counts["dataset"] = self.dataset_id if self.source == "huggingface" else None
        counts["revision"] = self.revision
        counts["pipeline_fingerprint"] = self.pipeline_fingerprint
        counts["pipeline_version"] = PIPELINE_VERSION
        counts["chunker_version"] = CHUNKER_VERSION
        counts["max_documents"] = self.max_documents
        counts["dataset_scan_complete"] = self.max_documents is None
        metrics = {**counts, "run_complete": self.max_documents is None}
        _atomic_json(self.output_dir / "metrics.json", metrics)
        sample_metrics_file = None
        if self.max_documents is not None:
            sample_metrics_file = f"metrics_sample_{self.max_documents}.json"
            _atomic_json(self.output_dir / sample_metrics_file, metrics)
        _atomic_json(
            manifest_path,
            {
                "pipeline_version": PIPELINE_VERSION,
                "dataset": self.dataset_id if self.source == "huggingface" else "local-jsonl",
                "revision": self.revision,
                "pipeline_fingerprint": self.pipeline_fingerprint,
                "parser_version": "legal-html-evaluation-v0.4",
                "chunker_version": CHUNKER_VERSION,
                "dataset_scan_complete": self.max_documents is None,
                "legal_corpus_approved": False,
                "embedding_performed": False,
                "metrics_file": "metrics.json",
                "sample_metrics_file": sample_metrics_file,
            },
        )

