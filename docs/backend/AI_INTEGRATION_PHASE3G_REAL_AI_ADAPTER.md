# AI × Backend — Phase III-G: RealLegalRagAIAdapter và E2E offline qua spawn thật

Ngày: 2026-11-04. Nền `9908543` + thay đổi chưa commit của III-A…F.1 (giữ nguyên). Chưa commit/push.
Trạng thái: **PARTIALLY COMPLETE — chỉ hoàn thành ở mức offline integration.** Không phải production-ready.
Không gọi Gemini, không gọi Supabase, không chạy SQL, không apply migration, không bật API/worker, không đọc/sửa `.mcp.json`.

## 0. Tóm tắt điều hành
- Đã có `RealLegalRagAIAdapter`: một lớp **ghép nối** các thành phần AI core hiện có (`ExtractionReviewAdapter` → `MvpContractReviewService` → `bridge_risk_report`). Không viết lại thuật toán nào.
- E2E offline chạy qua **spawn thật** (`ContractWorker` → `BoundedAdapter` → child cô lập → adapter → retrieval IPC → broker của parent → repository giả → Report Bridge → validator backend → ghi báo cáo qua repository giả). **13/13 pass.**
- Trong quá trình làm E2E, phát hiện và sửa 3 vấn đề thật (xem §8): (a) chất lượng báo cáo bị mất khi hạ cấp; (b) điều khoản chưa sàng lọc đầy đủ có thể ra `completed`; (c) văn bản trước tiêu đề "Điều 1" bị loại thầm lặng.
- **Blocker còn lại (không tự vá, cần quyết định):** (1) latency: AI deadline 60 s không đủ về nguyên tắc cho pipeline đầy đủ; (2) regeneration có thể làm cạn ngân sách retrieval dùng chung; (3) chưa kiểm chứng namespace/statement_timeout trên DB thật; (4) khóa Gemini nằm trong settings được pickle sang child.

## 1. Khảo sát entrypoint AI pipeline (Task 1)
| Câu hỏi | Trả lời (từ code thật) |
|---|---|
| Entrypoint điều phối | `MvpContractReviewService.review_clauses_traced(clauses, contract_id, ocr_run_id)` (`services/mvp_contract_review.py`) → `MvpContractRiskReport` |
| Đầu vào | `list[ContractClause]` từ `extract_contract_clauses(ContractExtractionResult)` (`services/contract_legal_retrieval.py`) |
| OCR | `GeminiVisionOcrProvider` / `build_extraction_orchestrator` (`services/extractions.py`, `integrations/ai/gemini_ocr.py`) → `ContractExtractionResult` |
| OCR → clauses | `extract_contract_clauses` (chỉ tách từ tiêu đề "Điều N" đầu tiên) |
| Gọi Legal RAG | `HybridRetrievalService.retrieve/expand` qua `LegalRetrievalRepository` (Protocol 4 phương thức) |
| Tạo báo cáo | `MvpContractReviewService._finalize_clause` → `MvpContractRiskReport` |
| Dependency injection | `generator` (`.generate(clause)`), `retrieval` (`HybridRetrievalService`), `reasoner` (`.generate_selection(...)`, tùy chọn), `lexical_query_builder` (cờ, mặc định tắt) — **đã inject được, không cần sửa AI core** |
| Có thể reuse | toàn bộ pipeline; `ExtractionReviewAdapter` (OCR + cache OCR + kiểm tra identity); `BoundedAdapter`; `bridge_risk_report`; `compose_review_service` (mới, chỉ ghép) |
| Thiếu | seam để đưa **chất lượng báo cáo** (đã hạ cấp) lên tầng evidence → **đã thêm** (`CandidateAssessment.input_quality`, chỉ hạ cấp) |
| Không đoán | `CandidateGenerator`, `CandidateAssessment`, `evidence_from_extraction`, `GeminiExtractorFactory` đều đã đọc chữ ký thật trước khi dùng |

**Phát hiện quan trọng về OCR provenance:** `source_sha256` của trang là SHA-256 của **file nguồn** mà OCR nhận (`extractions.py: _file_sha256(path) != source_hash`), không phải hash văn bản. AI core yêu cầu hash này để nguồn trích dẫn hợp lệ (`quote_source_hash_missing` nếu thiếu). Fixture E2E tính hash từ file thật adapter ghi ra, đúng như pipeline thật — không bịa.

**Phát hiện về cổng nguồn:** AI core chặn retrieval (`source_blocked`) khi chủ đề truy vấn không được neo vào văn bản hợp đồng bằng bộ neo có sẵn (`_ANCHORS`, ví dụ "tiền đặt cọc"). Đây là hành vi đúng, không nới. Dữ liệu E2E dùng đúng cụm neo.

## 2. Kiến trúc thực tế
```
ContractWorker.review_once  (parent: claim/lease/finish qua repository)
  └─ BoundedAdapter (parent): spawn child, pipe JSON, ACK, deadline
       └─ [child] RealLegalRagAIAdapter.analyze
            └─ ExtractionReviewAdapter: OCR (extractor_factory) → cache trong workspace → identity check
                 └─ ServiceCandidateGenerator (lazy service, 1 lần/child)
                      ├─ extract_contract_clauses
                      ├─ MvpContractReviewService.review_clauses_traced
                      │     └─ retrieval → BrokeredLegalRetrievalRepository → IPC → RetrievalBroker (parent, ACK/fence/budget)
                      ├─ evidence_from_extraction (trang từ CHÍNH extraction đó)
                      └─ bridge_risk_report → CandidateAssessment(candidate, input_quality đã hạ nếu cần)
            └─ PipelineOutput(candidate, evidence)   ──► parent: validate backend, ghi báo cáo
```

## 3. Các file thay đổi (III-G)
| File | Loại | Nội dung |
|---|---|---|
| `backend/app/integrations/ai/real_legal_rag_adapter.py` | **mới** | `RealLegalRagAIAdapter`, `ServiceCandidateGenerator`, `analysed_completely`, `compose_review_service`, `LiveServiceFactory`, `create_real_legal_rag_adapter` (cổng `REAL_LEGAL_RAG_AI_ENABLED`) |
| `backend/app/integrations/ai/extraction_adapter.py` | sửa (tối thiểu) | `CandidateAssessment.input_quality` (tùy chọn), `_QUALITY_RANK`, chỉ hạ cấp, lỗi nếu nâng cấp |
| `backend/app/services/report_bridge.py` | sửa | hạ `DEGRADED` cả khi có điều khoản chưa sàng lọc đầy đủ (không chỉ khi mất nội dung rủi ro) |
| `backend/app/tests/test_real_legal_rag_adapter.py` | **mới** | 14 test đơn vị (không spawn) |
| `backend/app/tests/test_real_legal_rag_e2e.py` | **mới** | 13 test E2E qua spawn thật |
| `backend/app/tests/test_report_bridge.py` | sửa | +1 test (điều khoản chưa sàng lọc đầy đủ ⇒ degraded) |
| `backend/.env.example` | sửa | `REAL_LEGAL_RAG_AI_ENABLED=false` (placeholder, mặc định tắt) |
Không đổi: AI core (`mvp_contract_review.py`, `legal_retrieval.py`, `contract_legal_retrieval.py`, `contract_risk_presentation.py`, Gemini OCR/Query/Reasoning/Runtime/Embedding, `docs/ai/AI_PIPELINE.md`), `bounded_ai.py`, `ai_child_entrypoint.py`, `contracts.py`, `schemas/reviews.py`, migration 0014–0017, API.

## 4. RealLegalRagAIAdapter — trách nhiệm
- Đúng protocol `AIAdapter.analyze(context, *, regeneration=False) -> PipelineOutput` (có test chữ ký).
- **Không** giữ AI algorithm, **không** giữ DB client, **không** giữ parent broker.
- Chỉ ghép: OCR → service AI core → Report Bridge → evidence.
- Evidence được dựng từ **cùng extraction** mà service đã phân tích (không OCR lại, không dựng từ text do LLM sinh).

## 5. Vòng đời provider và khởi tạo
| Mục | Hành vi |
|---|---|
| Lúc tạo adapter | Ở **parent** (`create_real_legal_rag_adapter`), không gọi provider; xác minh namespace đã duyệt **trước khi** spawn |
| Pickle sang child | Chứa: factory OCR (settings Gemini OCR), `LiveServiceFactory` (namespace đã duyệt, settings embedding/query/reasoning). **Không** chứa client, repository, broker, khóa Supabase |
| Khởi tạo provider | **Trong child**, lười: `ServiceCandidateGenerator` gọi factory ở lần `__call__` đầu tiên của child |
| Giải phóng | Khi child kết thúc (process thoát). `__getstate__` xóa service cache khi pickle — test chứng minh không có state từ child cũ |
| Lỗi khởi tạo | Lỗi bình thường của worker (`PIPELINE_ERROR`); thông báo không chứa giá trị secret |
| Cấu hình thiếu/sai | `create_real_legal_rag_adapter` fail closed: cần `REAL_LEGAL_RAG_AI_ENABLED=true`, `LEGAL_RAG_RETRIEVAL_ENABLED=true`, namespace đã duyệt; test kiểm tra thông báo chỉ nêu tên biến |
| `.env.example` | Chỉ placeholder, không giá trị thật |

**Lưu ý:** khóa Gemini nằm trong settings được pickle sang child (đây là thiết kế đã có: "trusted adapter pickled with its settings"). Không phải khóa database. Không có khóa Supabase trong payload (test: `SECRET` không xuất hiện trong bytes pickle).

## 6. Cô lập credential và tiến trình (Task 10)
Phân biệt rõ ba lớp:
1. **Cô lập tiến trình:** child là process spawn riêng (CPython 3.12), pipe JSON có ACK, bị terminate khi hết hạn/mất parent (có sẵn, không đổi).
2. **Tước credential:** `child_environment` allowlist (có sẵn); E2E đo trực tiếp: **không có biến nào chứa SUPABASE/SERVICE_ROLE trong child** dù parent có đặt (`test_the_child_reaches_retrieval_only_through_the_broker…`).
3. **Ràng buộc hệ điều hành:** **không có** — không dùng sandbox OS. Đây là isolation theo tiến trình và môi trường, không phải sandbox chống mã độc cùng người dùng.

Các bất biến (Task 10):
| Bất biến | Bằng chứng |
|---|---|
| Service-role không sang child | E2E: biến môi trường của child không chứa SUPABASE/SERVICE_ROLE; pickle không chứa khóa |
| DB client không pickle | Adapter pickle test; repository chỉ là `BrokeredLegalRetrievalRepository` có `__slots__` |
| Child chỉ đọc qua broker (whitelist, không write) | III-C/D tests (allowlist 4 thao tác) |
| Namespace đã duyệt | III-D/E tests + manifest verify lúc khởi động |
| Start ACK trước DB read | III-D test + E2E lease test |
| Finish/receipt bị từ chối ⇒ kết quả không tới child | E2E `…lease_lost…` (receipt refused ⇒ `repo.report is None`, child không nhận) |
| Lỗi không lộ nội dung | E2E sentinel test: lỗi chứa `SECRET` và câu hợp đồng ⇒ không xuất hiện trong báo cáo, repository calls, log |
| Child không giả mạo `backend_validation` | III-D test |

## 7. OCR evidence và identity (Task 3–4)
| Yêu cầu | Trạng thái | Bằng chứng |
|---|---|---|
| `pages` từ cùng OCR blocks mà AI dùng | **Đạt** | evidence dựng từ cùng `extracted` mà `extract_contract_clauses` đọc (unit test `test_the_evidence_pages_are_exactly_the_extraction_pages`) |
| Không OCR lại | **Đạt** | OCR cache trong workspace (có sẵn); unit test không gọi OCR hai lần |
| Không tin `pages` do candidate khai | **Đạt** | candidate không có trường pages; evidence do adapter tạo |
| Contract ID từ context, phải khớp report | **Đạt** | generator kiểm tra identity trước khi review; bridge kiểm tra `report.contract_id` (test: report của hợp đồng khác bị từ chối `identity_mismatch`) |
| Source span trỏ đúng block/trang | **Đạt có điều kiện** | clause lấy từ cùng pages; E2E chứng minh quote `verified` ở trang 1; **chưa kiểm** trên OCR thật nhiều trang/ảnh |
| Trang thiếu, rỗng, uncertain | **Một phần** | rỗng/unreadable: E2E; uncertain: `uncertain_pages` truyền qua bridge (test có sẵn); **chưa có E2E nhiều trang** |
| Điều khoản kéo qua nhiều trang, Unicode NFD, OCR whitespace | **Chưa kiểm trong E2E** | đã kiểm ở mức quote/policy (III-F/F.1); không có E2E riêng — **gap** |
| Không đưa OCR text vào log | **Đạt có kiểm** | E2E sentinel test không thấy câu hợp đồng trong log |

## 8. Các lỗi thật phát hiện và đã sửa (RED → GREEN)
| # | Phát hiện | Cách phát hiện | RED | Sửa | GREEN |
|---|---|---|---|---|---|
| 1 | Seam không mang được chất lượng báo cáo ⇒ hạ cấp của bridge bị mất, báo cáo vẫn `completed` | test đơn vị | `CandidateAssessment` không có `input_quality` | thêm trường tùy chọn, chỉ hạ cấp, chặn nâng cấp | 3/3 |
| 2 | Văn bản **trước** "Điều 1" bị loại thầm lặng (`extract_contract_clauses` bỏ đi) | chạy thật `extract_contract_clauses` | không có kiểm tra | `analysed_completely` ⇒ degraded | test + E2E |
| 3 | Văn bản **không có cấu trúc điều** vẫn ra `completed` (AI gom thành một clause `unresolved`) | chạy thật | — | cùng `analysed_completely` | test |
| 4 | Điều khoản **chưa sàng lọc đầy đủ** ra `completed` (AI core báo `incomplete`) — vi phạm "không báo completed khi thiếu thông tin" | E2E với reasoner = None | bridge test RED: `quality_downgraded=False` | bridge hạ cấp khi `incomplete > 0` | 1 test + bridge 85→86 |
| 5 | Fixture pickle lỗi: `OcrProviderError` có keyword-only ⇒ không unpickle trong child ⇒ child chết ⇒ `PIPELINE_ERROR` thay vì retry | E2E retry | retry không xảy ra | fixture tạo lỗi **trong child** (`ocr_error=(category, retryable)`) | E2E retry |
| 6 | Reasoner giả trả `request_count=1` ⇒ `invalid_usage` (giao thức thật luôn 2 request: đếm + sinh) | E2E + probe trực tiếp | `SCREENING_BUDGET_OVERRUN` | fake đúng giao thức (2 request) | E2E happy |
| 7 | Neo `deposit` không khớp "Khoản cọc" ⇒ `source_blocked` ⇒ không retrieval | probe trực tiếp (`attempt.outcome=source_blocked`) | `calls == []` | dữ liệu dùng đúng cụm neo "tiền đặt cọc" | E2E happy |
| 8 | Hai kỳ vọng sai trong test của tôi (chuỗi "Chưa xác minh" trong overall; lease-lost phải "không có finish") | đọc báo cáo thật | — | sửa assertion theo `UNVERIFIED_BASIS` và theo hành vi thật (finish `failed`, không report) | E2E |

Không có lỗi nào được xử lý bằng cách nới policy, nới ngưỡng, hay sửa test để che lỗi.

## 9. Context-Aware Policy trong E2E
Chuỗi thật: policy được gọi với `source_pages` = trang trích xuất (`output.evidence.pages`). Quan sát thật: mô tả rủi ro chứa đúng câu hợp đồng đã xác minh được **giữ nguyên văn** trong explanation và được chấp nhận; báo cáo `completed`. Không có kết luận pháp lý nào được sinh; `legal_references=[]` trong mọi finding; overall `undetermined`.
Trường hợp "nội dung thiết yếu bị loại" đã được kiểm trong III-F.1 (bridge tests) và được E2E `needs_attention` khi có điều khoản chưa sàng lọc. Chưa có E2E riêng cho "mô tả rủi ro bị loại" trên pipeline thật — **gap**.

## 10. Report completeness và content omission (Task 4 / §13)
Quy tắc hiện tại (bảo thủ, không đổi schema):
- Mất mô tả rủi ro do policy ⇒ `DEGRADED` ⇒ `needs_attention`.
- Điều khoản chưa sàng lọc đầy đủ ⇒ `DEGRADED` ⇒ `needs_attention` (sửa trong III-G).
- Văn bản không phân tích được hết (trước tiêu đề đầu, không có cấu trúc điều) ⇒ `DEGRADED` ⇒ `needs_attention`.
- Lý do/câu hỏi/mục làm rõ bị loại (thứ yếu) ⇒ ghi trong `limitations`, không đổi trạng thái.
**Nợ kiến trúc (không tự sửa schema):** `input_quality` vốn là chất lượng **đầu vào OCR**, đang bị dùng để báo **đầu ra bị lược**. Đây là sai nghĩa nhẹ; đề xuất tương lai: `report_completeness` / `content_integrity_status` (cần thay đổi hợp đồng công khai — không làm trong III-G).
Trạng thái suy giảm hiện **đủ để không báo completed giả** trong các trường hợp đã kiểm, nhưng không liệt kê chính xác nội dung bị lược cho người dùng (chỉ đếm).

## 11. Regeneration (Task 6)
| Câu hỏi | Trả lời |
|---|---|
| AI core có regeneration? | **Không.** Regeneration chỉ do backend (`review_reports._generate_validated_report`) kích hoạt khi candidate lỗi schema/policy; AI core chạy lại từ đầu. Risk Selection có retry cục bộ theo window (`clause_screening`), nhưng đó là trong một lần chạy |
| Reuse OCR? | **Có** — `ocr-result.json` trong workspace của session (cùng `work_dir` qua các child của cùng review) |
| Reuse clause extraction? | **Có** — hệ quả trực tiếp của OCR cache (clauses tái tính từ cùng extraction) |
| Reuse retrieval evidence? | **Không** — mỗi lần chạy lại service gọi retrieval lại; không có cache |
| Reuse Gemini embeddings? | **Không** trong code hiện tại (có `EmbeddingCache` tùy chọn, không kích hoạt) |
| Child thứ hai có state của child đầu? | **Không** (process mới). Chỉ có: workspace (OCR cache), broker và ngân sách (shared theo session phía parent), request id (reset theo child — đã sửa ở III-E) |
| Có làm cạn budget? | **Có thể.** `for_mvp_review`: 180 lần đọc tổng/review (60 mỗi nhánh). Một lượt đầy đủ dùng tới ~60 search + ~60 lexical + ~60 evidence **trong trường hợp tối đa** (30 truy vấn × 2 lần). Lượt regeneration lặp lại toàn bộ retrieval ⇒ có khả năng vượt 180 ⇒ `RETRIEVAL_BUDGET_EXCEEDED` ⇒ AI core coi là lỗi dịch vụ (`LegalVectorStoreError`), dừng retrieval sau 2 lỗi liên tiếp ⇒ báo cáo lần 2 **ít căn cứ hơn** nhưng vẫn `UNVERIFIED`. **Chưa đo trên pipeline thật** — đây là phân tích từ hằng số và code. |
| Có được phép reset budget? | **Không** — không làm |
| Regeneration có tăng số attempt vượt quy định? | Không: backend vẫn cho một lần regeneration (có sẵn) |
| E2E regeneration | **Chưa thực hiện end-to-end.** Bridge luôn tạo candidate hợp lệ schema/policy, nên đường regeneration không được kích hoạt tự nhiên trong pipeline này. Kích hoạt có chủ đích sẽ cần một candidate lỗi — vi phạm nguyên tắc "không mock kết quả cuối". |
**Kết luận:** regeneration là **blocker** cho chất lượng/chi phí (không phải lỗ hổng bảo mật vì ngân sách không bị reset). Đề xuất (chưa làm): cache retrieval theo `(query_text, namespace)` ở **parent, trong phạm vi một review** — cần duyệt vì đổi hành vi budget.

## 12. Deadline và latency budget (Task 7)
| Giai đoạn | Giới hạn thực tế (từ code) | Ai sở hữu | Hủy thật được? | Rủi ro |
|---|---|---|---|---|
| Toàn bộ AI attempt (child) | `ai_timeout_seconds` = 60 s (`ReviewSettings`), child bị terminate khi hết | `BoundedAdapter` (parent) | Có — terminate child (process) | **Cao:** pipeline đầy đủ (OCR nhiều trang + ~30 truy vấn + embedding + screening) có thể vượt 60 s; chưa đo |
| Lease job | `lease_seconds` = 180 s; ràng buộc `≥ 2·ai_timeout + 60` = 180 | DB (fencing) | Không (hết hạn) | Trung bình: lease đủ cho 1 attempt + cleanup, không đủ cho 2 attempt đầy đủ |
| OCR (Gemini) | theo `GeminiOcrSettings` (retry có budget ở `GeminiRuntime`) | child | Bằng terminate child | Trung bình, chưa đo |
| Query generation | `GeminiLegalQuerySettings.timeout_ms` = 30 s/lần, 2 attempts | child (GeminiRuntime) | Không hủy HTTP, chỉ timeout | Cao khi nhân 30 truy vấn |
| Embedding truy vấn | `GeminiEmbeddingSettings.timeout_ms` + retry | child | Như trên | Trung bình |
| Retrieval 1 lần đọc | `retrieval_timeout_seconds` = 10 s (parent chờ); phase bound repository = 20.75 s | parent | **Không** — RPC không hủy được, thread bỏ rơi tối đa 4 | Cao: RPC treo có thể chạy tiếp ở PostgreSQL |
| Screening (reasoner) | theo `ScreeningLimits` (ngân sách request/token) | AI core | Không | Trung bình |
| Bridge + validator backend | CPU, không I/O | parent | — | Thấp |
| Ghi báo cáo / cleanup | `cleanup_reserve` trong `ReviewDeadline` | parent | — | Thấp |

**Đánh giá tính khả thi của 60 s:** Với cấu hình hiện tại, một lượt đầy đủ có nhiều lời gọi Gemini tuần tự và nhiều lần đọc DB; **không thể bảo đảm trong 60 s**. Trong E2E (fake, không mạng), toàn bộ 13 test chạy trong ~70 s tổng, mỗi test vài giây, nên E2E **không chứng minh** gì về latency thật. **Blocker — cần owner quyết định** (tăng `ai_timeout_seconds` và lease tương ứng, hoặc tách giai đoạn). Không tự tăng giá trị để test pass.

## 13. Lỗi và log an toàn (Task 5 / §16)
- Lỗi OCR retryable ⇒ `TransientAIError` ⇒ worker `retry_review_job` (E2E). Non-retryable ⇒ `PIPELINE_ERROR` (E2E).
- Lỗi bridge/validator ⇒ mã cố định (`ReportBridgeError.code`), không chứa văn bản (test có sẵn III-F).
- Lỗi nhà cung cấp chứa sentinel ⇒ worker `PIPELINE_ERROR`, sentinel không vào repository calls và không vào log (E2E).
- Không có `except` nào nuốt lỗi để tạo báo cáo thành công.

## 14. Feature gates và factory (Task 9)
| Cổng | Mặc định | Ghi chú |
|---|---|---|
| `REAL_LEGAL_RAG_AI_ENABLED` | `false` (`.env.example`) | Phải đúng `true`; khác ⇒ `ValueError` nêu tên biến |
| `LEGAL_RAG_RETRIEVAL_ENABLED` | `false` | Bắt buộc `true` để dựng adapter; đã có từ III-E |
| Worker review (`MVP_REVIEW_API_ENABLED`) | `false` | **Không đổi** |
| Import module | không gọi provider/DB | test: `create_real_legal_rag_adapter` không khởi tạo gì khi tắt |
| `run_contract_worker.py` | không tự chạy | Operator có thể truyền `AI_ADAPTER_FACTORY=app.integrations.ai.real_legal_rag_adapter:create_real_legal_rag_adapter` với `--allow-real-ai` — **chưa chạy thử** (cần Gemini/DB thật). Chuỗi factory khớp regex đã có |
| Unbounded worker | không được phép | `ContractWorker(bounded=False)` vẫn không nhận retrieval (III-E) |

## 15. Kết quả kiểm thử (RED/GREEN và E2E)
### 15.1 Đơn vị (không spawn)
- RED: `test_real_legal_rag_adapter.py` ban đầu: `AttributeError/TypeError` ở seam (chưa có `input_quality`).
- GREEN: 14/14 (sau sửa seam, `analysed_completely`, adapter, factory).
### 15.2 E2E qua spawn thật (`test_real_legal_rag_e2e.py`)
Các lần chạy thất bại trước khi sửa (RED thật, §8 #5–#8) và kết quả cuối:
| Test | Kết quả | Ý nghĩa |
|---|---|---|
| happy path (completed, 1 finding deposit, quote verified p.1, không legal ref, undetermined) | pass | chuỗi đầy đủ qua spawn |
| empty legal retrieval | pass | finding vẫn `UNVERIFIED_BASIS` |
| child không có credential (đo trong child) | pass | `credential_variables == []`; khóa không vào `repo.calls` |
| OCR retryable ⇒ retry | pass | `retry_review_job` |
| OCR non-retryable ⇒ failed | pass | không report |
| unreadable ⇒ needs_attention / DOCUMENT_UNREADABLE | pass | không report |
| identity mismatch ⇒ failed | pass | không report |
| text trước Điều 1 ⇒ degraded | pass | |
| lease lost trước retrieval ⇒ không đọc DB, không report | pass | fencing qua receipt |
| retrieval treo ⇒ bị bỏ rơi, review vẫn kết thúc an toàn | pass | < 60 s |
| sentinel trong lỗi nhà cung cấp ⇒ không rò | pass | |
| adapter pickle không có khóa | pass | |
| (thêm) multi-page / 2 khối OCR / Unicode NFD / PDF / ảnh PNG-JPEG / regeneration / budget regeneration / persistence rejection / policy-excluded essential end-to-end | **chưa có** | xem §16 |
Lệnh: `python -m pytest -q app/tests/test_real_legal_rag_e2e.py app/tests/test_real_legal_rag_adapter.py` ⇒ **26 passed** (sau sửa cuối).

### 15.3 Mutation check (đã chạy)
| Mutant | Kết quả |
|---|---|
| bỏ guard "chỉ hạ cấp" ở seam | bị phát hiện (1 fail) |
| `analysed_completely` luôn True | bị phát hiện (3 fail) |
| bỏ kiểm tra identity trong generator | bị phát hiện (1 fail) |
| `__getstate__` giữ service | bị phát hiện (1 fail) |
| bridge không hạ cấp khi incomplete | bị phát hiện (1 fail) |
Sau khôi phục: 112 passed (test đơn vị + E2E + bridge).

### 15.4 Regression đầy đủ
Môi trường ACL đúng (cùng cấu hình các phase trước). Chạy full suite: **4 failed, 3096 passed, 20 skipped** (lần chạy đầu có 1 lỗi mới, đã sửa và chạy lại targeted).

| Chạy | Kết quả |
|---|---|
| Mốc III-F.1 | 3 failed, 3070 passed, 20 skipped |
| Lần full đầu của III-G | 4 failed, 3096 passed, 20 skipped |
| Nguyên nhân lỗi mới | `test_worker_entry_point_is_off_by_default…` — chú thích trong `.env.example` chứa chuỗi `LEGAL_RAG_RETRIEVAL_ENABLED=true`, đúng chuỗi test cấm để giữ cờ tắt. Đã đổi cách diễn đạt chú thích (giá trị cờ không đổi). Targeted sau sửa: `test_parent_retrieval` + `test_real_legal_rag_adapter` = **89 passed** |
| Phân loại | Regression **do chính thay đổi III-G**, đã sửa; không sửa test để che |
| Lần full sau sửa | **chưa chạy lại** (chi phí ~17 phút). Kết quả kỳ vọng là 3 failed / 3109 passed, nhưng đây là suy luận, chưa đo |
| Test mới III-G | 14 (adapter) + 13 (E2E) + 1 (bridge) = 28 |

- 3 lỗi legacy: `test_legal_reasoning_risk_heldout.py::test_heldout_unfaithful_proposals_are_rejected` — không sửa.
- 20 skip: corpus không nằm trong clean MVP PR, như các lượt trước.

## 16. Điều đã kiểm và chưa kiểm (trung thực)
**Đã kiểm (offline, fake):**
- Spawn thật của child, IPC, broker, ACK, lease fencing (receipt refused), budget theo nhánh, deadline retrieval, retry OCR, không credential trong child, không rò secret qua log/repo, report validate bằng schema backend, không legal reference, UNVERIFIED, overall undetermined, không completed giả khi thiếu sàng lọc/văn bản.
**Chưa kiểm:**
- **Gemini thật** (OCR, query, embedding, reasoner): không gọi. Hành vi chỉ kiểm với fake đúng giao thức (2 request/lần, trả về schema).
- **Supabase thật**: không gọi. **Namespace không được xác minh trong DB thật**; `statement_timeout` **không** được kiểm chứng; RPC không được chạy trên DB.
- **Latency thật**: không đo. Không có bằng chứng 60 s đủ.
- **Regeneration end-to-end** và **cạn budget thật**: chưa chạy; phân tích ở §11 từ code.
- **OCR thật**: nhiều trang, ảnh chất lượng thấp, bảng biểu, Unicode NFD trên PDF thật, điều khoản kéo qua nhiều trang: chưa có E2E.
- **Persistence thật**: chỉ repository giả (`WorkerRepository`), không có DB.
- **Chạy `run_contract_worker.py` với adapter thật**: chưa.
**Không tuyên bố:** production readiness; hard cancellation của RPC; sandbox OS; chất lượng pháp lý của báo cáo; tỷ lệ từ chối nhầm của policy trên hợp đồng thật.

## 17. Rủi ro còn lại
1. Latency vượt 60 s ⇒ attempt bị terminate ⇒ `LLM_TIMEOUT` lặp lại (retry) hoặc thất bại; không ghi báo cáo giả, nhưng không dùng được.
2. Regeneration làm cạn budget retrieval ⇒ báo cáo lần 2 ít căn cứ (vẫn UNVERIFIED).
3. RPC treo có thể chạy tiếp ở PostgreSQL; tối đa 4 thread bị bỏ rơi.
4. Khóa Gemini trong payload pickle sang child (trong bộ nhớ, không log trong test); không có sandbox OS.
5. Policy ngôn từ là heuristic từ khóa; cụm nhạy cảm không dùng từ khóa có thể lọt (hạn chế đã biết từ III-F.1).
6. Cổng nguồn của AI core phụ thuộc bộ neo tiếng Việt cố định; hợp đồng dùng cách diễn đạt khác sẽ không có retrieval (an toàn nhưng giảm độ phủ).
7. `extract_contract_clauses` chỉ tách theo tiêu đề "Điều N": văn bản không có tiêu đề được coi là "không phân tích đầy đủ" (degraded) — đúng hướng nhưng có thể gây `needs_attention` cho nhiều hợp đồng thật.
8. Hiển thị lời gợi ý AI bị lặp nhãn ("Tiền cọc. Tiền cọc: …") do wording của AI core — chất lượng văn bản, không ảnh hưởng an toàn.
9. `input_quality` dùng cho đầu ra bị lược (nợ kiến trúc, §10).

## 18. Blocker trước live E2E (cần owner)
1. **Latency/deadline:** quyết định `ai_timeout_seconds` và `lease_seconds` (hiện 60 s / 180 s) — tăng hoặc tách giai đoạn. *Không tự đổi.*
2. **Regeneration vs budget:** chọn cách (cache retrieval per-review ở parent, hoặc chấp nhận suy giảm) — cần duyệt vì đổi hành vi budget.
3. **DB:** xác minh namespace trong `DevelopmentRAG`, `statement_timeout` cho vai trò truy xuất, số migration 0017 và lịch sử thực thi (UNVERIFIED).
4. **Gemini:** cấu hình khóa/hạn mức, và một lượt chạy có ngân sách trên OCR/PDF synthetic (cần phê duyệt riêng).
5. **Chất lượng:** đo tỷ lệ từ chối nhầm của policy và tỷ lệ `needs_attention` trên hợp đồng synthetic thật.
6. **Môi trường:** CI chạy suite spawn với ACL đúng (shell PowerShell 7 từng làm hỏng kiểm tra ACL).

## 19. Phase tiếp theo đề xuất (chưa làm)
**Phase III-H — Latency & budget đo được (offline trước):** đo thời gian từng giai đoạn bằng fake có độ trễ mô phỏng; mô hình hóa 60 s / 180 s; đề xuất cấu hình (không tự áp dụng); thiết kế cache retrieval per-review ở parent cho regeneration (test trước, không bật). Sau đó mới đến preflight namespace ở parent (cần DB owner).

## 20. Cam kết trạng thái
- Phase III-G: **PARTIALLY COMPLETE / BLOCKED** cho live. Offline integration: **đạt** cho các tiêu chí đã liệt kê, với các gap ở §16.
- Không commit, không push, không bật flag, không đụng `.mcp.json`.
- Dừng tại checkpoint.
