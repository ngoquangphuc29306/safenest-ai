"""Export a private, offline OCR review for the verified S01 contract image."""

from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from PIL import Image

from app.core.config import GeminiOcrSettings
from app.integrations.ai.gemini_ocr import GeminiVisionOcrProvider, OcrProviderError
from app.schemas.extractions import ContractExtractionResult, ExtractedBlock, UncertaintySpan
from app.services.contract_legal_retrieval import extract_contract_clauses
from app.services.extractions import DigitalPdfExtractor, ExtractionRouter

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "contracts"
SOURCE_IMAGE = FIXTURES / "1.0.jpg"  # S01 in the previous sorted-path live probes.
OUTPUT = FIXTURES / "review_output"
_ARTICLE = re.compile(r"^Điều\s+[0-9]{1,3}\s*[.:-]?", re.IGNORECASE)


def highlighted(text: str, spans: list[UncertaintySpan]) -> str:
    """Escape OCR data before marking exact half-open uncertainty intervals."""
    boundaries = sorted({0, len(text), *(value for span in spans
                                        for value in (span.start_offset, span.end_offset))})
    parts = []
    for start, end in zip(boundaries, boundaries[1:], strict=False):
        piece = html.escape(text[start:end], quote=True)
        if any(span.start_offset < end and span.end_offset > start for span in spans):
            parts.append(f'<mark title="OCR chưa chắc chắn">{piece}</mark>')
        else:
            parts.append(piece)
    return "".join(parts)


def render_review(extraction: ContractExtractionResult, clauses: list, run_id: str) -> str:
    cards = []
    review_count = sum(bool(item.query_generation_blockers) for item in clauses)
    for index, item in enumerate(clauses, start=1):
        blockers = item.query_generation_blockers
        status = "Cần review" if blockers else "Đủ điều kiện tạo query"
        marker = _ARTICLE.match(item.source_text)
        label = marker.group().strip() if marker else (
            "Preamble / phần đầu" if index == 1 else "Đoạn chưa rõ tiêu đề"
        )
        flags = ", ".join(blockers) if blockers else "Không có blocker từ OCR/segmentation"
        cards.append(
            f'<article class="card" id="fragment-{index}" data-clause-id="{html.escape(item.clause_id)}" '
            f'data-page="{item.page_number}" data-block="{item.block_index}" '
            f'data-start="{item.start_offset}" data-end="{item.end_offset}">'
            f'<h3>#{index} · {html.escape(label)} <span class="badge">{status}</span></h3>'
            f'<p class="meta">Trang {item.page_number} · block {item.block_index} · '
            f'offset [{item.start_offset}, {item.end_offset}) · '
            f'{html.escape(item.segmentation_method)} · {len(item.uncertainty_spans)} span</p>'
            f'<p class="meta">Blockers: {html.escape(flags)}</p>'
            f'<pre>{highlighted(item.source_text, item.uncertainty_spans)}</pre>'
            f'<label>Đánh giá: <select aria-label="Đánh giá fragment {index}">'
            '<option value="unreviewed">Chưa đánh giá</option>'
            '<option value="correct">Correct</option>'
            '<option value="incorrect">Incorrect</option>'
            '<option value="needs_review">Needs Review</option>'
            '</select></label> '
            f'<label>Ghi chú: <input aria-label="Ghi chú fragment {index}" type="text" maxlength="500"></label>'
            '</article>'
        )
    blocks = []
    for page in extraction.pages:
        for block_index, block in enumerate(page.blocks):
            blocks.append(
                f'<section><h3>Trang {page.page_number} · block {block_index}</h3>'
                f'<pre>{highlighted(block.text, block.uncertainty_spans)}</pre></section>'
            )
    document = f'''<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src file:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'">
<title>S01 · OCR clause review</title>
<style>
body{{font-family:system-ui,sans-serif;margin:0;background:#f5f5f2;color:#18202a}}
header{{padding:1rem 1.5rem;background:#173c54;color:white}}
main{{display:grid;grid-template-columns:minmax(320px,1fr) minmax(420px,1fr);gap:1rem;padding:1rem}}
.panel{{background:white;border:1px solid #cbd3d8;border-radius:8px;padding:1rem;min-width:0}}
.image{{max-width:100%;height:auto;display:block;margin:auto}}
.sticky{{position:sticky;top:1rem;align-self:start;max-height:calc(100vh - 2rem);overflow:auto}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:0.95rem/1.5 ui-monospace,monospace;background:#fafafa;padding:0.8rem;border:1px solid #dde2e5}}
mark{{background:#ffcc66;color:#111;padding:0 1px}}
.card{{border-top:2px solid #d4dde2;padding:0.75rem 0}}
.meta{{font-size:0.85rem;color:#475569}}
.badge{{font-size:0.78rem;background:#e7f0f2;border-radius:4px;padding:0.2rem 0.4rem}}
input,select,button{{font:inherit;padding:0.4rem;margin:0.2rem 0.5rem 0.2rem 0}}
button{{cursor:pointer}}
@media(max-width:850px){{main{{grid-template-columns:1fr}}.sticky{{position:static;max-height:none}}}}
</style></head><body>
<header><h1>Đối chiếu OCR · S01</h1><p>Run mới {html.escape(run_id)} ·
{len(clauses)} fragments · {review_count} cần review · {len(clauses)-review_count} đủ điều kiện tạo query.
Dữ liệu chỉ lưu trong thư mục riêng tư trên máy.</p></header>
<main><section class="panel sticky"><h2>Ảnh gốc</h2><img class="image" src="../1.0.jpg" alt="Ảnh hợp đồng gốc S01"></section>
<section class="panel"><h2>Văn bản OCR nguyên văn</h2><p class="meta">Màu vàng = span OCR chưa chắc chắn.
Đối chiếu cả vùng không tô màu với ảnh.</p>'''
    document += "".join(blocks)
    document += ("<h2>Fragments và đánh giá thủ công</h2>"
                 "<p>Chọn trạng thái từng fragment rồi tải JSON về máy. "
                 "Trang này không gửi dữ liệu tới server.</p>")
    document += "".join(cards)
    document += f'''<button id="export" type="button">Xuất kết quả đánh giá JSON</button></section></main>
<script>
document.getElementById('export').addEventListener('click', () => {{
  const fragments = Array.from(document.querySelectorAll('.card')).map(card => ({{
    clause_id: card.dataset.clauseId,
    page_number: Number(card.dataset.page), block_index: Number(card.dataset.block),
    start_offset: Number(card.dataset.start), end_offset: Number(card.dataset.end),
    rating: card.querySelector('select').value,
    note: card.querySelector('input').value
  }}));
  const result = {{schema_version: 1, run_id: '{run_id}', sample_id: 'S01',
    exported_at: new Date().toISOString(), fragments}};
  const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], {{type: 'application/json'}}));
  const link = document.createElement('a'); link.href = url;
  link.download = 'review_decisions.json'; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}});
</script></body></html>'''
    return document


def export() -> dict[str, object]:
    if OUTPUT.exists():
        raise FileExistsError("private review output already exists")
    with Image.open(SOURCE_IMAGE) as image:
        if image.format != "JPEG" or getattr(image, "n_frames", 1) != 1:
            raise ValueError("S01 is not a single-frame JPEG")
    before = hashlib.sha256(SOURCE_IMAGE.read_bytes()).hexdigest()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    settings = GeminiOcrSettings.from_env()
    settings = replace(settings, max_attempts=min(settings.max_attempts, 2))
    router = ExtractionRouter(DigitalPdfExtractor(settings), GeminiVisionOcrProvider(settings))
    extraction = router.extract(uuid4(), SOURCE_IMAGE, "image/jpeg")
    clauses = extract_contract_clauses(extraction)
    for item in clauses:
        block: ExtractedBlock = extraction.pages[item.page_number - 1].blocks[item.block_index]
        if block.text[item.start_offset:item.end_offset] != item.source_text:
            raise ValueError("clause source mismatch")
    if hashlib.sha256(SOURCE_IMAGE.read_bytes()).hexdigest() != before:
        raise ValueError("source image changed during review export")
    run_id = uuid4().hex
    payload = {
        "schema_version": 1, "sample_id": "S01", "run_id": run_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "source_image": "../1.0.jpg", "source_sha256": before,
        "ocr_method": extraction.method, "input_quality": extraction.input_quality,
        "ocr_usage": extraction.metadata.usage.model_dump() if extraction.metadata.usage else None,
        "fragments": [
            {**item.model_dump(mode="json"),
             "fragment_index": index,
             "review_blockers": item.query_generation_blockers,
             "query_generation_eligible": not bool(item.query_generation_blockers),
             "block_uncertainty_spans": [span.model_dump(mode="json")
                                         for span in extraction.pages[item.page_number - 1]
                                         .blocks[item.block_index].uncertainty_spans]}
            for index, item in enumerate(clauses, start=1)
        ],
    }
    OUTPUT.mkdir()
    (OUTPUT / "ocr_output.txt").write_text(extraction.text, encoding="utf-8")
    (OUTPUT / "clauses.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUTPUT / "review.html").write_text(render_review(extraction, clauses, run_id), encoding="utf-8")
    return {
        "run_id": run_id, "fragments": len(clauses),
        "review_required": sum(bool(item.query_generation_blockers) for item in clauses),
        "query_eligible": sum(not item.query_generation_blockers for item in clauses),
        "ocr_characters": len(extraction.text),
        "ocr_attempts": extraction.metadata.attempts,
        "review_html": str((OUTPUT / "review.html").resolve()),
    }


if __name__ == "__main__":
    try:
        print(json.dumps(export(), ensure_ascii=False))
    except OcrProviderError as exc:
        raise SystemExit(f"OCR export unavailable: {exc.category}; no review files written") from None
