# Contract review — đề xuất tối thiểu để Backend / AI / Frontend duyệt

Ngày đối chiếu baseline: **2026-10-27**; checkpoint MVP local **2026-10-29**.
**Các mục P chưa phê duyệt.** Đã có endpoint/model/worker prototype opt-in và test local theo
yêu cầu MVP mới, không còn giới hạn triển khai Week 1. Xem [handoff](../backend/MVP_FRONTEND_AI_HANDOFF.md)
và [bằng chứng](../backend/MVP_IMPLEMENTATION.md); chưa có actual RAG/LLM hoặc deploy cloud.
Checklist và bằng chứng: [WEEK1_STATUS.md](../backend/WEEK1_STATUS.md).

## 1. Phân biệt baseline và đề xuất

**B** = đã ghi trong baseline hiện có, không phải quyết định mới của lượt này.
**P** = đề xuất chi tiết còn cần Backend, AI, Frontend và nhóm trưởng xác nhận.

| Nội dung | Mức | Nguồn / nhận xét |
| --- | --- | --- |
| `POST /api/v1/contracts/{contract_id}/reviews`, bắt buộc Idempotency-Key, mới tạo trả 202 | B | API_CONTRACT §7, DECISION_LOG D-08 |
| `GET /api/v1/reviews/{review_id}` trả trạng thái và report trong cùng response, HTTP 200 khi đọc được | B | API_CONTRACT §7–8; không cần tự thêm `/status` hoặc `/report` |
| Review status tách job status; schema ba tầng; enum, giới hạn và nullability | B | DECISION_LOG D-05/D-15; AI_INTERFACE_CONTRACT §3–6 |
| Owner-only, kiểm tra backend, không lộ hợp đồng người khác, chặn đọc ngay khi nhận xóa | B | D-04/D-06/D-11/D-15; DATA_RETENTION |
| Envelope lỗi có code/message/request_id/details; UUID, ISO 8601 UTC | B | API_CONTRACT §1/9; `app/core/errors.py` đã có code dùng chung |
| JSON tạo review, tên `status_url`, replay HTTP 200, định dạng key, lỗi chưa ready | P | Mục 2–4 bên dưới; không được coi là đã duyệt |
| Kiểu Pydantic cụ thể, timestamp/page semantics bổ sung và artifact dùng chung | P | Mục 5; đã có runtime/artifact/test local, exact semantics P vẫn chờ đối chiếu |

Đối chiếu [API contract](API_CONTRACT.md), [AI contract](../ai/AI_INTERFACE_CONTRACT.md),
[database design](../architecture/DATABASE.md), [Decision Log](../architecture/DECISION_LOG.md)
và [frontend integration](FRONTEND_API_INTEGRATION.md). Không thay thế các baseline đó.

## 2. Tạo yêu cầu review

**B:** endpoint POST ở trên, user đã xác thực, không chạy AI đồng bộ trong request.

**P — request tối thiểu:** JSON body bắt buộc là `{}`, không nhận option, owner_id,
storage path, model hay corpus do client chọn. Trường lạ bị từ chối. `contract_id` là UUID.
Idempotency-Key đề xuất dùng UUID v4 do client tạo cho mỗi ý định phân tích mới; giữ nguyên
key cho retry cùng thao tác. Key minh họa: `90000000-0000-4000-8000-000000000001`.
Đây không phải access token; không ghi raw key vào log.

**P — response khi tạo mới, HTTP 202:**

```json
{
  "review_id": "50000000-0000-4000-8000-000000000001",
  "contract_id": "40000000-0000-4000-8000-000000000001",
  "status": "queued",
  "status_url": "/api/v1/reviews/50000000-0000-4000-8000-000000000001"
}
```

Các ID đều giả. `status` là snapshot lúc nhận, không hứa review vẫn queued khi client đọc
response. `status_url` là đường dẫn API tương đối, không phải URL Storage; đề xuất thêm
Location cùng giá trị. Không trả report, owner, job_id hoặc thông tin provider trong response tạo.

**B:** cùng user/key/resource_type và fingerprint trả cùng review/trạng thái; khác fingerprint
trả 409. DATABASE quy định lưu key ít nhất 24 giờ. Phân tích lại có chủ đích dùng key mới.

**P:** replay thành công trả HTTP **200**, cùng bốn trường trên với trạng thái hiện tại.
Fingerprint lấy operation/API version, contract UUID chuẩn hóa và body `{}`; không lấy token,
timestamp hay model/corpus hiện tại của server, để retry không đổi nghĩa khi cấu hình server đổi.
Phạm vi unique key theo user + resource_type, nên cùng key đổi contract cũng là conflict.

**P:** chỉ nhận contract của user đã xác minh, `upload_status=ready` và `deletion_status=active`.
Chỉ trả 202 sau khi review/job/idempotency được ghi nguyên tử; prototype migration 0005 đã có
và được thử PostgreSQL local, chưa approved/deploy cloud. Replay vẫn qua xác thực và truy cập hiện tại;
idempotency không được bỏ qua trạng thái xóa. Commit timeout có kết quả chưa rõ cần retry cùng key,
không tự dùng key mới để tạo lần phân tích thứ hai.

## 3. Theo dõi trạng thái và lấy kết quả

**B:** dùng chung GET `/api/v1/reviews/{review_id}`, không tạo thêm endpoint kết quả.
Response theo `ContractReviewResponse` Tier 1. Ví dụ HTTP 200 khi đang chờ:

```json
{
  "review_id": "50000000-0000-4000-8000-000000000001",
  "contract_id": "40000000-0000-4000-8000-000000000001",
  "status": "queued",
  "error_code": null,
  "created_at": "2026-10-27T00:00:00Z",
  "started_at": null,
  "completed_at": null,
  "report": null
}
```

Khi completed, giữ envelope trên với report Tier 2 khác null. Mẫu report tối thiểu bằng
dữ liệu giả dưới đây chỉ để duyệt schema, không phải kết quả AI thực tế hoặc kết luận pháp lý:

```json
{
  "schema_version": "1.0",
  "corpus_version": "demo-corpus-v1",
  "input_quality": "acceptable",
  "document_summary": "Ví dụ hợp đồng thuê phòng dùng để duyệt schema báo cáo.",
  "findings": [],
  "overall_assessment": {
    "summary": "Ví dụ này chưa có đủ bằng chứng để đánh giá mức độ rủi ro của hợp đồng.",
    "overall_risk_level": "undetermined",
    "limitations": ["Dữ liệu minh họa, chưa chạy pipeline AI."]
  },
  "disclaimer": "Thông tin chỉ mang tính chất tham khảo, không phải tư vấn pháp lý chính thức."
}
```

Ma trận đã có trong baseline, phải dùng nguyên nghĩa:

| status | error_code | report |
| --- | --- | --- |
| queued / processing | null | null |
| completed | null | Khác null |
| needs_attention, unreadable | DOCUMENT_UNREADABLE | null |
| needs_attention, degraded | null | Khác null, input_quality=degraded |
| failed | SCHEMA_VALIDATION_FAILED / LLM_TIMEOUT / PIPELINE_ERROR | null |
| cancelled | REVIEW_CANCELLED | null |

GET đọc được một review failed vẫn trả **HTTP 200** với trạng thái nghiệp vụ failed,
không biến thành HTTP 500/503. Nếu deletion đã được chấp nhận, read-block 404 có ưu tiên;
không trả report hoặc cancelled payload qua một tài nguyên đã bị chặn truy cập.
Frontend dừng polling ở terminal state, phân biệt lỗi GET với review failed, dùng backoff;
chưa đề xuất số giây polling, SLA, phần trăm tiến độ hoặc worker/job API mới.

## 4. Quyền, lỗi HTTP và request_id

Tái sử dụng xác minh Supabase Auth và ApiError/ErrorEnvelope hiện có. Danh tính và owner
được backend xác minh; không dùng service key làm user token, không tin owner/role từ body.
Admin không mặc nhiên được đọc hợp đồng của người khác. Không trả/log raw OCR, prompt,
token, khóa, storage path hoặc provider exception. Trích dẫn được phép chỉ nằm trong report
owner-only đã xác minh, không xuất ra log hoặc API phòng công khai.

| Tình huống | HTTP / mã | Mức |
| --- | --- | --- |
| Thiếu/token sai | 401 / AUTHENTICATION_REQUIRED, WWW-Authenticate: Bearer | B: cơ chế backend hiện có |
| UUID sai; body/key sai theo đề xuất | 422 / VALIDATION_ERROR | P: validation chi tiết cho review |
| Content-Type không phải JSON | 415 / UNSUPPORTED_MEDIA_TYPE | P |
| Không tồn tại, không sở hữu, đã nhận xóa | 404 / RESOURCE_NOT_ACCESSIBLE | B: chống lộ tài nguyên và read-block |
| Contract của chính user nhưng upload chưa ready | 409 / CONTRACT_NOT_READY | P: mã mới, chỉ sau xác minh ownership |
| Idempotency key trùng nhưng fingerprint khác | 409 / IDEMPOTENCY_CONFLICT | B: HTTP 409; P: tên mã cụ thể |
| Vượt quota review khi policy được chốt | 429 / RATE_LIMIT_EXCEEDED, Retry-After dương | B: format chung; P: scope/ngưỡng/cách đếm review |
| Dịch vụ tạm thời không dùng được | 503 / DEPENDENCY_UNAVAILABLE | B: envelope/cách phân loại sẵn có |
| Lỗi nội bộ chưa xác định | 500 / INTERNAL_ERROR | B: lỗi an toàn; không đổi lỗi DB thành 404 |

Các lỗi HTTP dùng chính envelope `error: {code, message, request_id, details}`.
`request_id` là UUID server sinh cho lỗi như code hiện tại; khác review_id và Idempotency-Key.
Chưa có correlation ID xuyên request/worker hoặc header X-Request-ID trên mọi response;
không tự thêm request_id vào report Tier 2 hay khẳng định đã có tracing toàn hệ thống.
Policy rate limit review còn chờ chốt; không tự áp 5 upload/phút hoặc slot upload cho review.

## 5. Đặc tả model Pydantic cần nhóm AI / Backend đối chiếu

Thiết kế dưới đây đã có runtime tại `backend/app/schemas/reviews.py`: `ContractReviewResponse`,
`ContractReviewReport` và `LLMCandidateReport`, cùng [artifact JSON Schema](../ai/schemas/contract_review-1.0.json)
có test drift. Không suy ra các P semantics hoặc code ở repo AI riêng đã được nhóm xác nhận.

**B:** model dùng `ConfigDict(extra="forbid")`; ba tầng tách riêng. Danh mục dự kiến:

| Model | Trường / kiểu dự kiến và nguồn |
| --- | --- |
| ReviewCreateRequest | P: object không có trường, chỉ nhận `{}` |
| ReviewAccepted | P: review_id UUID, contract_id UUID, status ReviewStatusEnum, status_url str đường dẫn tương đối |
| ContractReviewResponse | B: review_id/contract_id UUID, status enum, error_code mã chuẩn hoặc None, created_at UTC datetime, started_at/completed_at UTC datetime hoặc None, report ContractReviewReport hoặc None |
| ContractReviewReport | B: schema_version `1.0`, corpus_version str, input_quality enum, document_summary str, findings list[Finding], overall_assessment OverallAssessment, disclaimer str do backend cấp |
| Finding | B: finding_id str, category/severity enum, title str, contract_quote ContractQuote, explanation str, legal_references list[LegalReference], recommended_questions/actions list[str], limitations list[str] |
| ContractQuote | B: text str hoặc None, quote_status enum; P: page int >=1 hoặc None, đánh số trang từ 1 |
| LegalReference | B: legal_document_id UUID, document_number/article_number str, clause_number str hoặc None, source_url URL HTTP(S), corpus_version str; đối chiếu dữ liệu nguồn bởi pipeline |
| OverallAssessment | B: summary str, overall_risk_level enum, limitations list[str] |
| LLMCandidateReport / LLMCandidateFinding | B: đúng tập trường Tier 3 của AI_INTERFACE_CONTRACT §5.3; không có quyền cấp system ID, quote_status hoặc legal references authoritative |

Enum giữ nguyên theo AI contract §5.4, không thêm status `running` vào review hoặc
`informational` vào overall_risk_level. Giới hạn đã duyệt phải biểu diễn bằng Field/
Annotated/StringConstraints, không coi các con số này là đề xuất mới:

| Trường | Ràng buộc đã duyệt |
| --- | --- |
| findings | Tối đa 30; có thể rỗng, không sinh phát hiện để đủ số lượng |
| document_summary | 10–1000 ký tự |
| overall_assessment.summary | 20–1500 ký tự |
| title / explanation | 5–200 / 20–2000 ký tự |
| legal_references / questions / actions mỗi finding | Tối đa 5 phần tử từng danh sách |
| Từng question/action / quote text | Tối đa 300 / 1000 ký tự |

Validator liên trường phải bảo đảm ma trận status/error/report; quote unavailable có text
null/rỗng, verified có text khác rỗng; corpus_version tham chiếu khớp report. Quote khó xác
minh do OCR phải là uncertain, không tự gán unavailable. Degraded không tự buộc undetermined;
chỉ thiếu bằng chứng mới phải undetermined, không mặc định low.

Pydantic chỉ kiểm tra hình dạng và ràng buộc biểu diễn được. Nó không chứng minh quote khớp
file gốc, nguồn luật có thật/verified_active, ownership hoặc tính chính xác pháp lý; các phần
đó do pipeline/backend kiểm tra sau này. Không thêm giới hạn mới cho limitations/disclaimer
hoặc các chuỗi/danh sách chưa có bound đã duyệt.

**P cần chốt:** dùng AwareDatetime cho timestamp, nullable đúng ma trận; terminal state có
completed_at, started_at được null khi chưa từng chạy; khi có timestamp thì thứ tự phải hợp lý.
AI và Backend cần chỉ định module/schema artifact Pydantic dùng chung hoặc phiên bản tương thích,
export JSON Schema và fixture synthetic từ artifact đó. Không coi bảng trong .md là artifact đã test.

## 6. Phiếu xác nhận và ranh giới công việc

- [ ] Backend/Frontend duyệt body `{}`, UUID v4 key, JSON tạo review, status_url/Location và replay 200.
- [ ] Backend/AI duyệt điều kiện upload ready/active, CONTRACT_NOT_READY và lỗi idempotency cụ thể.
- [ ] AI/Backend cung cấp hoặc đối chiếu artifact Pydantic ba tầng; chốt page/timestamp semantics.
- [ ] Frontend xác nhận GET chung cho polling/report và ma trận null/error/terminal.
- [ ] Nhóm trưởng xác nhận contract Tuần 1; chỉ rõ owner/version cho các điểm P được duyệt.

Không đánh dấu các ô này chỉ vì có tài liệu/code/test. Prototype transaction/jobs/worker và
schema đã được triển khai theo yêu cầu MVP mới; quota review phải được cấu hình rõ khi bật,
không có mặc định mượn upload. Lịch polling, exact P details và production rollout vẫn chờ
nhóm duyệt. OCR dev được giữ; actual RAG/LLM thuộc nhóm AI, mock không là phân tích pháp lý.
