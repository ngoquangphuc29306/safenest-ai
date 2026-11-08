# Final integration audit — local prototype, không chứng nhận production

> Cập nhật sau audit: [MVP_AUDIT_FIXES](MVP_AUDIT_FIXES.md) mô tả protocol v2,
> scratch recovery và media ID; các số 548/70 và 0001–0009 bên dưới là checkpoint lịch sử.

Ngày 2026-10-29. Worktree `backend-mvp-dev`, source `feat/backend-mvp-completion-dev`.
HEAD **4019ddb58aec9ca966135182399e4276639d4e71**. Read-only `git ls-remote origin refs/heads/dev`
vòng này trả cùng SHA; chưa thấy code AI mới trên dev. Không rebase/merge/push hoặc gọi cloud.
Bằng chứng vòng trước 517/60 giữ riêng; kết quả mới xem [validation status](MVP_VALIDATION_STATUS.md).

## OCR: trách nhiệm và trạng thái

| Thành phần | Trách nhiệm / trạng thái | Tránh ghi trùng như thế nào |
| --- | --- | --- |
| GeminiVisionOcrProvider | Page candidate + uncertainty/usage/attempts; retry nội bộ theo implementation đã merge | Không sửa prompt, model selection, thuật toán hoặc retry của nhóm AI |
| DigitalPdfExtractor / ExtractionRouter / ExtractionOrchestrator | Pure ContractExtractionResult; selectable PDF dùng PyMuPDF, fallback hiện là toàn PDF khi text không đủ | Adapter gọi đúng orchestrator; không xây engine OCR thứ hai |
| ContractExtractionService.extract_and_persist | Legacy: tải source, extract, upload JSON rồi INSERT metadata; không có lease/journal crash-safe | Giữ signature/hành vi khi review flag=false; flag=true hoặc không hợp lệ thì chặn trước IO. Không chạy song song với review jobs |
| ExtractionReviewAdapter | Optional AIAdapter wrapper: gọi extractor factory trong child, nối candidate generator, chuyển extraction thành evidence | Không upload JSON/INSERT contract_extractions. Giữ pipeline output và HTTP/report contracts hiện có |
| BoundedAdapter.session | Một private workspace cho initial + tối đa một regeneration, mỗi lần vẫn là child có deadline riêng | OCR cache atomic/fsync, pin review/contract/source hash/MIME; parent/child locks và cleanup/recovery bảo vệ dữ liệu tạm |
| ContractWorker + DB RPC | queued → processing → terminal/retry; claim token/lease quyết định kết quả có được nhận hay không | Chỉ finish hợp lệ lưu report; token cũ hoặc deletion không được ghi lại |

Không có extraction status API mới. Với đường review mới, intermediate OCR chỉ ở private
workspace; `review.status=processing` bao gồm extraction/generation. `contract_extractions`
vẫn hỗ trợ artifact cũ và deletion manifest, nhưng worker không tự tạo bản sao bền vững.
Sau crash trước cache commit hoặc job retry ở workspace mới, OCR **có thể phải chạy lại**;
không hứa exactly-once provider billing. Không có report trùng từ HTTP retry hoặc stale finish.

Retryable OcrProviderError được chuyển thành TransientAIError để job retry có giới hạn;
permanent OCR failure thành PIPELINE_ERROR. Document unreadable không sinh báo cáo giả.
Hard adapter deadline giữ error taxonomy đã có; việc tách OCR timeout thành mã mới cần AI/Backend
duyệt, không tự thêm enum. Provider Retry-After/latency nhiều trang phải được AI kiểm chứng
với budget worker trước chạy thật. Test không gọi Gemini hoặc model bên ngoài.

## Cách nhóm AI nối adapter, không đổi API liên nhóm

Nhóm AI có thể giữ AIAdapter riêng. Helper dưới đây là lựa chọn nội bộ có sẵn, không ép
đổi API của repo AI. Factory và generator phải ở cấp module để spawn được; không truyền
live SDK client, lambda hoặc closure chứa client sang child.

```python
from app.core.config import get_gemini_ocr_settings
from app.integrations.ai.extraction_adapter import (
    CandidateAssessment, ExtractionReviewAdapter, GeminiExtractorFactory,
)

def build_adapter():
    return ExtractionReviewAdapter(
        GeminiExtractorFactory(get_gemini_ocr_settings()), generate_candidate,
    )

def generate_candidate(extraction, context, *, regeneration):
    # Implement in the reviewed AI module: retrieval/generation/assessment.
    # Do not call ContractExtractionService, upload artifacts or write review/job state.
    raise NotImplementedError("AI team supplies the real candidate generator")
```

Đây là wiring minh họa, **không phải factory hoàn chỉnh hoặc endpoint đã hoạt động**.
Generator trả CandidateAssessment(candidate, evidence_sufficient, assessed_risk). OCR text/
uncertainty chính thức được bridge lấy từ bản extraction gốc, generator nhận deep copy nên
không được sửa nguồn quote. Flags/model/provider/privacy approval vẫn bắt buộc trước real AI.
`scripts.local_ocr_worker_fixture` chỉ local, PyMuPDF + MOCK candidate, có guard cấm remote OCR.

## Backup/restore: bằng chứng và giới hạn chính xác

`scripts/local_restore_drill.py` chạy trong stack mới do harness sở hữu:

1. Chụp logical app schemas `public`/`safenest_private` cùng data/constraints/ACL, giữ trong RAM.
   Không dump auth passwords/sessions/JWTs hoặc Storage schema. Chỉ backup UUID Auth của
   bốn user giả và hai object source/derived đã chỉ định; bytes cũng chỉ trong RAM.
2. Sau deletion thật trên source local, restore snapshot cũ vào DB template0 mới và bucket
   private mới. DB này **không nối PostgREST/API**: không mở traffic trước replay.
3. Kiểm tra source có tombstone completed mới hơn backup, replay qua RPC deletion, xác nhận
   contract/review reads và create review bị từ chối trước purge; dọn bytes/metadata rồi
   kiểm tra replay idempotent, current-object ACL và RLS. Chỉ drop đúng DB/bucket do drill tạo.

Lỗi thực gặp 42501 khi restore platform default ACL: `pg_dump --no-owner` có section Owner:-
nhưng câu lệnh vẫn thuộc supabase_admin. App-only drill loại riêng DEFAULT ACL của platform
role cho **future objects**, giữ nguyên mọi ACL của object hiện có và RLS; không cấp membership
admin hoặc bỏ qua lỗi SQL. Đây không phải full Supabase project restore.

Tombstone nguồn được giữ trong RAM của phép thử; replay tạo local request ID mới và được
đối chiếu với resource/tombstone gốc. **Chưa có ledger độc lập bền vững, mapping restore IDs,
backup scheduler/PITR/Auth recovery/provider guarantee được duyệt hoặc triển khai.** Vì vậy
drill đạt không đóng release criterion backup/restore production. Xem [runbook](MVP_RECOVERY_RUNBOOK.md).

## API/Frontend

Audit runtime effective routes bằng iterator của FastAPI đang cài: **43 paths, 52 operations**,
operation IDs không trùng, protected dependencies có Bearer/401, binary responses và envelope
422 đúng. Thêm khai báo OpenAPI cho lỗi middleware 413/429/500/503 đã tồn tại, không đổi runtime
status code. Snapshot OpenAPI được cập nhật và có drift tests.

[Năm response HTTP synthetic đã quan sát](../api/examples/backend-local.synthetic.json) gồm
401, upload201, MOCK report200, room page200 và validation422. UUID/timestamp thay bằng placeholder;
không giữ request headers/token/cookie/Storage path. Test đối chiếu response DTO runtime.
File này không là kết quả pháp lý thật hoặc dataset đánh giá AI.

Frontend dùng [handoff](MVP_FRONTEND_AI_HANDOFF.md) + OpenAPI, giữ `deposit_vnd=null`, decimal
area dạng chuỗi, phân biệt job status/review status. Polling/report là GET hiện có; không có
callback/webhook endpoint được duyệt. Error envelope dùng request_id; HTTP error code là
string mở, review.error_code là tập chuẩn riêng. Không suy ra tracing request→worker đã có.

Upload từ browser: multipart field `file`, Authorization Bearer; để browser đặt Content-Type
và boundary, không tự gán application/json hoặc multipart thiếu boundary. Tạo review dùng
JSON `{}` + UUID-v4 Idempotency-Key; retry cùng ý định giữ key. Sau 404/deletion phải xóa
report khỏi cache UI; DELETE202 chưa đồng nghĩa xóa xong. Chưa bật flags thì 503 có chủ đích.

## Vấn đề còn thiếu, theo ưu tiên

| Mức | Vấn đề / quyết định | Người xử lý |
| --- | --- | --- |
| High — trước dữ liệu thật | Real Gemini/RAG/LLM generator, nguồn luật verified, semantic/effective-date assessment và tập evaluation chưa có bằng chứng liên repo | AI + Backend + reviewer pháp luật |
| High — rollout | Approve exact DTO/P items, activation/admin provisioning, file policies/quota/retention và scope reports | Trưởng nhóm + Frontend/Backend |
| High — vận hành | Ledger độc lập/restore-ID mapping, full backup/Auth/Storage recovery, retention exceptions/provider handling | Ops + trưởng nhóm/privacy |
| High — cần fault-injection trước release | `ContractWorker.review_once` tải source trước khi tạo bounded workspace; nếu download/parent bị treo vượt lease rồi tiếp tục sau delete, report vẫn bị fence nhưng chưa chứng minh không tạo scratch muộn hoặc còn private bytes trong RAM. Cần phối hợp quiescence/activation/stop acknowledgment, không suy từ lease expiry rằng process đã dừng | Backend + Ops |
| Medium — multi-instance | Shared rate counter, scratch inventory nhiều máy, Linux locks/process/crash, resource/page/render budgets | Backend + AI + Ops |
| Medium — release | GitHub CI mới, load/p95 và đầy đủ acceptance combinations chưa chạy | Backend + QA |
| Medium — lịch sử | Trùng ID D-16: xem đề xuất dưới đây | Trưởng nhóm + AI |

## Đề xuất giải quyết D-16, chưa phê duyệt

Giữ nguyên D-16 Gemini Vision OCR đã merge. Đề xuất dùng **D-17 nếu chưa được nhóm khác cấp**
cho quyết định embedding BKAI768/pgvector, ghi provenance của xác nhận người dùng và link lịch
sử D-16 embedding cũ. Sau leader duyệt mới cập nhật cross-reference AGENTS/kiến trúc/database;
không xóa/rewrite quyết định OCR. Model BKAI768 đã chốt, không mở lại lựa chọn model; revision,
segmenter/version, chunking/hybrid và corpus rollout vẫn chờ AI. Lượt này không sửa Decision Log.

## Git và điều kiện PR

Danh sách phân nhóm: [MVP_COMMIT_PLAN](MVP_COMMIT_PLAN.md); toàn bộ phạm vi:
[MVP_CHANGESET](MVP_CHANGESET.md). Staging là snapshot để người dùng review, không phải một
commit lớn được duyệt. Chưa commit/push/PR/merge. Chỉ tạo PR vào dev sau review staged diff,
chốt các P items ảnh hưởng integration, đối chiếu dev lần cuối và được phép push; GitHub CI
phải chạy trên commit thực tế trước merge. Ba tài liệu gốc được bảo vệ không đưa vào index.
