# Trusted Legal Resolver — Phase 2B-B1

B1 là bridge Python nội bộ, dựa trên HEAD `7fc29f8`. Chưa bật resolver/v3 trong
worker production, chưa nạp registry thật và không thực thi SQL. Đọc cùng
[Phase 1](TRUSTED_LEGAL_RESOLVER.md), [Phase 2A](TRUSTED_LEGAL_RESOLVER_PHASE2A.md)
và [AI provenance](AI_PROVENANCE.md). Những tài liệu trước là checkpoint lịch sử.

## Luồng dữ liệu và ranh giới tin cậy

```mermaid
flowchart LR
    T[Trusted Backend inputs — B2 loader chưa có] --> S[ReviewedResolverSnapshot]
    T --> I[FrozenReviewIdentity]
    C[LLM candidate — không đáng tin cậy] --> V[Schema / policy hiện có]
    V --> R[Phase 1 resolve_snapshot — không I/O]
    S --> R
    R --> P[Reference + reviewed context cùng admission pass]
    P --> B[Report 1.0 + CitationEvidenceBundle]
    I --> B
    B --> A[Provenance finish ACK của parent]
    A --> O[CitationReviewResult + ParentValidationReceipt]
```

`ResolutionResult.reviewed_citations` giữ đúng context đã dùng để tạo từng
`LegalReference`, sau khi collapse duplicate, xử lý mơ hồ, sắp thứ tự và giới hạn
5 references. B1 không dựng evidence từ ID/URL/điều khoản do candidate tự khai và
không đọc metadata lại sau khi assemble report.

`ReviewedResolverSnapshot` nhận inventory đã nạp sẵn, pipeline, manifest/policy
context, reviewed citations và source approval epochs. Nó kiểm tra kiểu, duplicate,
inventory, corpus, pipeline và hash nội dung chunk. `resolve_snapshot()` tái sử dụng
admission core của Phase 1 mà không gọi repository. Không thêm DB/network I/O theo
finding. Đường `resolve()` cũ giữ cách đọc view hiện có.

**Typed input không tự chứng minh quyền kiểm duyệt.** B2 còn phải đọc releases,
approval/status/epoch, hashes và pipeline từ registry đáng tin cậy. Caller của seam
này phải là Backend; tuyệt đối không map trực tiếp request/LLM JSON thành trusted
snapshot. Các fixture `example.invalid`, applicability callback và source approvals
trong test là dữ liệu tổng hợp, không phải luật hay policy production đã phê duyệt.

## Parent-owned receipt và ACK

`ProvenanceRecorder(..., citation_context=identity.context)` là seam opt-in. Nó:

1. Đóng băng job/lease/review/run/contract/corpus và digest của frozen citation context.
2. Theo dõi các start/finish đã được RPC `record_review_component_event` ACK `True`.
3. Gắn backend-validation start vào candidate call đúng generation.
4. Chỉ cấp `ParentValidationReceipt` sau validation finish ACK thành công, candidate
   đã finish thành công, generation khớp và report digest có mặt.

Receipt giữ **call ID thật đã gửi tới provenance sink**, không sinh ID thay thế.
Receipt không có constructor nhận UUID; không phải HTTP/LLM/IPC DTO. `operation()`
chỉ cho lấy receipt sau khi context manager thoát thành công, đồng thời kiểm tra
call/generation/corpus/digest. Rejected/unknown validation generation không được cấp
receipt accepted; thiếu candidate finish hoặc sai generation cũng không được cấp.

Không tracing, sink chỉ thu event, thiếu ACK, sai frozen context hoặc receipt của
call khác đều không trả accepted result. Parent IPC guard hiện có vẫn chặn child
khai stage `backend_validation` hoặc finish call do parent tạo. Test B1 có Windows
spawn qua `BoundedAdapter`; receipt được cấp ở parent sau IPC, không truyền từ child.

Đây là capability ở ranh giới ứng dụng, không phải sandbox chống mã Python độc hại
đang chạy với quyền Backend. RPC/lease/transaction/ACL ở database vẫn cần độc lập
kiểm tra khi B4 tích hợp. Không log receipt, lease token hoặc payload report.

## Kết quả và evidence

Entry point opt-in: `generate_citation_review(adapter, analysis_context, identity,
snapshot=None)`. Nó dùng cùng vòng validation tối đa hai candidate của v2, giữ
nguyên policy, quote verification, limitations và schema report `1.0`.

`CitationReviewResult` giữ report/status, accepted generation, frozen identity,
resolution context, snapshot, bundle, canonical evidence digest và parent receipt.
`validate()` kiểm tra lại payload report có thể thay đổi, digest, identity, context
và evidence so với context resolver đã giữ trước khi giao cho writer tương lai.

| Trường hợp | Evidence outcome / hành vi |
| --- | --- |
| Không có cấu hình registry và không truyền snapshot | `not_configured`, không references |
| Có snapshot/release nhưng không hints, không match hoặc policy không nhận | `abstained`, giữ limitation |
| Admission đủ context và approval phù hợp | `verified`, evidence cùng reference/context |
| Zero findings | Bundle header trung thực, danh sách findings rỗng |
| MOCK không findings | Report DEMO, không citation giả; receipt có cờ mock từ parent |
| MOCK cố trả findings có verified citations | Lỗi trusted pipeline, không trả accepted result |
| Input unreadable | Không report/bundle/accepted receipt; giữ `needs_attention` |
| Thiếu source approval, sai identity/hash/pipeline hoặc mất ACK | Lỗi trusted pipeline; không regeneration thêm |

Bundle dùng models/canonical UTF-8/SHA-256 Phase 2A và
`validate_report_binding()`: tối đa 30 findings, 5 references/finding,
100 context chunks/reference, 256 KiB. Không cắt context để vừa giới hạn. Article,
clause nullable, source/chunk hashes và approval epoch lấy từ reviewed snapshot;
evidence không chứa raw contract text, search hints, prompts hoặc embeddings.

`CitationLedgerRepository.acknowledge()` hiện yêu cầu parent receipt thay cho UUID
tùy ý, kiểm tra job/lease/run/review/contract/corpus/context/report trước RPC. Đây vẫn
là opt-in prototype. B1 **không gọi** `record_citation_validation` hoặc finish v3 trong
worker production. Đường finish prototype vẫn cần ledger/transaction kiểm tra độc lập.

## Kiểm thử và giới hạn bằng chứng

`test_review_citation_bridge.py` dùng source `[DEMO]`, fake ACK/RPC và subprocess local:
same-snapshot binding, Unicode/null clause, IDs/digests/order/duplicate/context,
not-configured/abstention/MOCK/unreadable, ACK loss, rejected generation, regeneration
budget, parent-only receipt, bounded IPC và giới hạn protocol thực tế. Test 256 KiB
tăng số finding có đủ 100 chunks, không padding bằng nội dung riêng tư hoặc truncate.

Chạy từ `backend`, không nạp dotenv thật:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
$env:PYTHONDONTWRITEBYTECODE='1'
.\.venv\Scripts\python.exe -B -m pytest -q app/tests/test_review_citation_bridge.py app/tests/test_legal_resolver.py app/tests/test_legal_resolver_worker.py app/tests/test_citation_evidence.py app/tests/test_mvp_openapi.py
```

Kết quả của lượt chạy được báo riêng trong bàn giao; không cộng targeted vào full
suite. Không chạy lại SQL hoặc dịch vụ thật ở B1. Checkpoint SQL/services Phase 2A
không phải bằng chứng end-to-end mới cho bridge.

Checkpoint B1 trên Windows/Python 3.12: full pytest **1008 PASS, 0 FAIL, 0 SKIP**,
1 warning Starlette/httpx; targeted **198 PASS**, bao gồm **67 regression cases B1**
(các tập này chồng lặp). Ruff, pip check, compile 166 Python files/import 7 modules,
OpenAPI 43 paths/report `1.0`, kiểm tra liên kết và diff check đạt. Đây là test giả
lập cùng subprocess local, không phải SQL/Auth/PostgREST/Storage hoặc AI thật.

## Những bước chưa được triển khai

- **B2:** trusted registry/policy/manifest/pipeline loader và nguồn approvals thực.
- **B3:** disposable full-stack harness Auth/PostgREST/Storage/corpus/v3.
- **B4:** claim v3, parent deadline/lease budget, citation ACK/finalization v3 trong
  worker, receipt persistence và transaction revalidation.
- **B5:** cutover, drain, multi-host recovery/restore và kiểm tra withdrawal mới hơn backup.

Migrations 0001–0014, vector/citation SQL drafts, HTTP/OpenAPI, CLI và production
worker wiring giữ nguyên. Chưa quyết định legal policy, temporal applicability,
BKAI revision/preprocessing, corpus thật, retention hoặc rollout. B1 không chứng minh
legal verification end-to-end, AI/provider integration hoặc production readiness.
