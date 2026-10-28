"""Local Streamlit inspector for source-anchored legal chunk review.

PowerShell: python -m streamlit run scripts/legal_chunk_inspector.py -- --output-dir DIR --source-db FILE
"""

from __future__ import annotations

import argparse
import html
import sys
from pathlib import Path

from app.schemas.legal_chunk_review import LocalChunkReview
from app.schemas.legal_parser import LegalHtmlSource, ParserStatus
from app.services.legal_chunk_review import (
    append_review,
    list_documents,
    load_inspection,
    verify_chunk_spans,
)
from app.services.legal_chunker import LegalChunker
from app.services.legal_parser import LegalHtmlParser


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source-db", type=Path, required=True)
    parser.add_argument("--reviews-file", type=Path)
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    return parser.parse_args(argv)


def main() -> None:
    import streamlit as st

    st.set_page_config(page_title="SafeNest Legal Chunk Inspector", layout="wide")
    st.title("Legal Chunk Inspector · local technical review")
    st.caption("Chỉ đánh giá cấu trúc và độ trung thực nguồn. Không xác nhận hiệu lực pháp luật.")
    try:
        args = _arguments()
        checkpoint = args.output_dir / "checkpoint.sqlite"
        status = st.sidebar.selectbox(
            "Trạng thái", ("all", "chunked", "chunk_needs_review", "needs_review", "rejected"),
            key="pipeline_status_filter",
        )
        documents = list_documents(checkpoint, status=status)
        if not documents:
            st.info("Không có văn bản phù hợp trong checkpoint.")
            return
        document_id = st.sidebar.selectbox(
            "Document ID", [item[0] for item in documents],
            format_func=lambda value: f"{value} · {dict(documents)[value]}",
            key=f"document_id_{status}",
        )
        record = load_inspection(checkpoint, args.source_db, document_id)
    except (FileNotFoundError, KeyError, ValueError) as exc:
        st.error(f"Không đọc được snapshot/checkpoint: {exc}")
        return

    doc = record["document"]
    st.write(
        {
            "document_id": document_id,
            "pipeline_status": record["status"],
            "source_sha256": record["source_sha256"],
            "dataset_revision": doc.get("dataset_revision"),
            "parser_version_export": doc.get("parser_version"),
            "legal_status": doc.get("legal_status"),
            "legal_corpus_approved": doc.get("legal_corpus_approved"),
        }
    )
    with st.expander("Metadata nguồn và lý do quarantine", expanded=bool(record["quarantine"])):
        st.json({"metadata": doc.get("metadata"), "quarantine": record["quarantine"]})

    parsed = LegalHtmlParser().parse(
        LegalHtmlSource(
            document_id=document_id,
            raw_html=record["raw_html"].encode("utf-8"),
            origin="inspector_snapshot",
            dataset_revision=doc.get("dataset_revision"),
        )
    )
    st.caption(
        f"Parser hiện tại: {parsed.parser_version}, status={parsed.status.value}, "
        f"{len(parsed.blocks)} blocks, {len(parsed.nodes)} nodes"
    )
    st.json({"parser_warnings_current": [issue.model_dump(mode="json") for issue in parsed.issues]})
    if parsed.parser_version != doc.get("parser_version"):
        st.warning("Parser version khác export. Block highlight chỉ tin cậy khi source spans khớp.")

    chunks = record["chunks"]
    parents = record["parents"]
    preview = False
    if not chunks and parsed.status is ParserStatus.ACCEPTED_FOR_CHUNKING:
        preview = True
        result = LegalChunker().chunk(parsed, corpus_revision=doc["dataset_revision"])
        chunks = [chunk.model_dump(mode="json") for chunk in result.retrieval_chunks]
        parents = [parent.model_dump(mode="json") for parent in result.parent_contexts]
        st.warning(
            f"Technical preview hiện tại, không phải artifact export. "
            f"Chunk status={result.validation_status.value}; codes={result.validation_codes}"
        )
    if record["status"] != "chunked":
        st.error("Văn bản vẫn ở quarantine. Preview và review không thay đổi trạng thái pipeline.")

    selected = None
    if chunks:
        chunks.sort(key=lambda chunk: (chunk["order"], chunk["chunk_id"]))
        selected = st.selectbox(
            "Chunk", chunks,
            format_func=lambda chunk: (
                f"{chunk['order']:04d} · {chunk['chunk_type']} · "
                f"{chunk.get('article_number') or '-'} / {chunk.get('clause_number') or '-'}"
            ),
        )
    selected_blocks = set(selected["source_block_indices"]) if selected else set()
    spans_match = verify_chunk_spans(parsed.canonical_text, selected) if selected else False
    left, right = st.columns(2)
    with left:
        st.subheader("HTML / text nguồn")
        raw = record["raw_html"]
        if len(raw) > 200_000:
            st.warning("HTML hiển thị 200.000 ký tự đầu. Tải file để xem đủ; dữ liệu gốc không bị cắt.")
        st.code(raw[:200_000], language="html")
        st.download_button("Tải HTML đầy đủ", raw, file_name=f"{document_id}.html", mime="text/html")
        st.caption("Block được tô vàng thuộc chunk đang chọn; thứ tự theo Parser hiện tại.")
        with st.container(height=480):
            for block in parsed.blocks:
                safe = html.escape(block.text)
                color = "#fff2a8" if block.block_index in selected_blocks else "#f6f6f6"
                st.markdown(
                    f'<div style="background:{color};padding:6px;margin:4px 0">'
                    f'<b>#{block.block_index} · {block.kind.value} · '
                    f'{html.escape(block.source_dom_path)}</b><br><pre style="white-space:pre-wrap">'
                    f"{safe}</pre></div>",
                    unsafe_allow_html=True,
                )
        if selected and spans_match:
            with st.expander("Source spans trong canonical text"):
                for span in selected["source_spans"]:
                    start, end = span["start"], span["end"]
                    st.markdown(
                        f'<mark>block #{span["block_index"]} [{start}:{end}]</mark> '
                        f'<code>{html.escape(parsed.canonical_text[start:end])}</code>',
                        unsafe_allow_html=True,
                    )
    with right:
        st.subheader("Chunk / parent context")
        if selected is None:
            st.info("Không có chunk: parser chưa đạt cổng kiểm tra hoặc nguồn rỗng.")
            return
        if not spans_match:
            st.error("Source spans không khớp Parser hiện tại; không dùng highlight làm bằng chứng.")
        st.code(selected["source_text"], language="text")
        st.caption("Retrieval text gồm ngữ cảnh bổ sung, không phải trích dẫn nguyên văn.")
        st.code(selected["retrieval_text"], language="text")
        parent = next(
            (item for item in parents if item["parent_context_id"] == selected.get("parent_context_id")),
            None,
        )
        if parent:
            with st.expander("Parent context"):
                st.code(parent["source_text"], language="text")
                st.json({key: value for key, value in parent.items() if key != "source_text"})
        with st.expander("Chunk metadata / provenance", expanded=True):
            st.json({key: value for key, value in selected.items() if key not in {"source_text", "retrieval_text"}})

        st.subheader("Human review · observation only")
        review_path = args.reviews_file or args.output_dir / "human_chunk_reviews.jsonl"
        with st.form("review_form"):
            reviewer = st.text_input("Reviewer ID (bắt buộc)")
            ratings = {}
            for key, label in (
                ("source_fidelity", "Source fidelity"),
                ("parent_scope", "Parent / scope"),
                ("conditions", "Điều kiện"),
                ("exceptions", "Ngoại lệ"),
                ("negation", "Phủ định"),
                ("numbers", "Số liệu / ngày tháng"),
            ):
                ratings[key] = st.selectbox(
                    label, ("uncertain", "pass", "fail", "not_applicable")
                )
            notes = st.text_area("Ghi chú", max_chars=4000)
            submitted = st.form_submit_button("Lưu observation")
        if submitted:
            if not reviewer.strip():
                st.error("Cần reviewer ID trước khi lưu.")
            else:
                review = LocalChunkReview(
                    reviewer=reviewer,
                    document_id=document_id,
                    chunk_id=selected["chunk_id"],
                    source_sha256=record["source_sha256"],
                    dataset_revision=doc["dataset_revision"],
                    parser_version=selected["parser_version"],
                    chunker_version=selected["chunker_version"],
                    notes=notes,
                    **ratings,
                )
                append_review(review_path, review)
                st.success(f"Đã lưu observation vào {review_path}. Không phê duyệt corpus.")
        if preview:
            st.caption("Preview chunk chưa xuất vào corpus; review gắn với version hiện tại.")


if __name__ == "__main__":
    main()
