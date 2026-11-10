# Cloud-4H — Chất lượng tài liệu tham khảo, phần mở đầu, truy xuất và độ trễ Gemini (offline)

Không gọi Gemini, không chạy worker, không tạo review, không sửa Legal RAG/migration/RLS/`independent_citation_eligible`/`.env`/cấu hình live, không commit.
Mọi truy cập Cloud trong phase này là **chỉ đọc** (SELECT, EXPLAIN, RPC tìm kiếm lexical) trên project `fntb…`. Dữ liệu tham chiếu: review `ab7102a3…` (Cloud-4G.2) và telemetry của nó.

## 1. Root cause

### P0 — Độ liên quan của tài liệu tham khảo
- Cổng hiện tại chỉ đo **trùng từ** giữa truy vấn của điều khoản và đoạn luật (≥ 2 từ, ≥ 20%). Nó không biết đoạn luật viết cho **giao dịch nào** hay **loại tài sản nào**.
- BLDS Điều 329: câu mở đầu "Ký cược là việc **bên thuê tài sản là động sản** giao cho bên cho thuê…" chia sẻ "thuê", "tài sản", "trả lại" với truy vấn về cọc thuê nhà; nhưng chế định chỉ áp dụng cho **động sản**.
- BLDS Điều 448: "**Bên bán** phải sửa chữa vật…" (Mục Hợp đồng mua bán) chia sẻ "sửa chữa", "hư hỏng" với điều khoản sửa chữa nhà thuê; nhưng đây là nghĩa vụ bảo hành của **người bán**.

### P0 — Phần mở đầu bị coi là `substantive`
- Tái hiện trên bản chép tay gần đúng của phần mở đầu (văn bản OCR của lần chạy không được lưu): từ duy nhất kích hoạt `_SUBSTANTIVE` là **"đồng ý"** trong câu chuẩn
  "hai bên **đồng ý** ký kết hợp đồng thuê nhà trọ với các điều khoản như sau:" — một câu chấp thuận hình thức, không phải nghĩa vụ.
- Bỏ câu đó đi thì phân loại thành **`unclassified`**, vẫn hạ chất lượng xuống `degraded`. Lý do: 6 dòng hành chính không khớp mẫu "positive evidence" nào:
  "Đà Nẵng, ngày … năm 2026" (địa danh + ngày), "Số: /HĐTNT", "Hôm nay, ngày …, tại địa chỉ:" (để trống/che), "BÊN CHO THUÊ (Bên A):",
  "Họ và tên:" / "Bà:" (giá trị bị che). Kết luận: phần mở đầu này **không chứa quyền, nghĩa vụ, số tiền hay cam kết**. `degraded` ở đây là dương tính giả của bộ phân loại bảo thủ.

### P1 — Truy xuất gần timeout 10 s
- **Không phải do thực thi DB.** `EXPLAIN ANALYZE` chỉ đọc trên Cloud: tìm kiếm dense **chính xác** 55–60 ms khi cache nóng (1,9 s lần lạnh đầu tiên); lexical (cụm từ phổ biến, 246 kết quả) 0,42 s. Index HNSW, GIN, btree đều có.
- Telemetry của lần live: `retrieve` 3,7–7,0 s (gồm embedding 0,7–1,5 s, dense và lexical); `expand` 1,3–2,8 s. `load_evidence` tải **toàn bộ hàng văn bản** gồm `canonical_text`: BLDS 0,86 MB, Luật Nhà ở 0,62 MB, và tải **lại** ở mỗi lượt truy xuất.
- **Lệch cấu hình là nguyên nhân trực tiếp của lần đọc bị bỏ:**
  - Cửa sổ broker `LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS=10` đúng bằng **một** lần thử của repository: connect 2 + write 2 + read 5 + pool 1 = 10 s.
  - Repository lại cấu hình 2 lần thử; cận pha là 20,75 s.
  - Lần thử đầu chạm `read` 5 s (phản hồi lớn hoặc mạng chậm) thì lần retry không còn chỗ, và broker bỏ cuộc gọi ở ~10 s (`retrieval: unknown`, 9,92 s).
  - Lúc đó chưa có telemetry theo từng lần đọc, nên **chưa biết lần đọc đó là dense, lexical hay expand**.

### P1 — Độ trễ Gemini
- **"503" thực chất là HTTP 504** (deadline phía Gemini). Có 3 lần ở `legal_query_generation` (`gemini-3.1-flash-lite`), mỗi lần ~29 s ⇒ 87 s.
  Điều khoản đầu mất cả hai lần thử nên không có truy vấn; một lần thành công chậm 18,8 s; các lần khác 1,0–5,9 s. Đây là độ chậm phía nhà cung cấp, không phải rate limit.
- **Chờ limiter 49,8 s:** pass 2 gửi 16 request (8 `count_tokens` + 8 generate) vào `gemini-3.5-flash-lite` trong ~10 s, vượt 15 RPM. Request thứ 16 phải chờ đến khi cửa sổ 60 s trượt qua. `count_tokens` bị tính vào RPM (đã xác nhận ở Cloud-4E).
- Sinh truy vấn: 10 request cho 8 điều (2 retry, backoff 0,5 s). Pass 1 chạy tuần tự nên mọi lần chờ 504 cộng dồn trực tiếp vào tổng thời gian.

## 2. Đã triển khai (offline, có test)

| Thay đổi | Tệp | Hành vi |
|---|---|---|
| Quy tắc liên quan theo chế định | `services/legal_relevance.py` (mới) | Đọc **câu mở đầu** của đoạn luật (tiêu đề Điều chỉ dùng khi câu mở đầu không nêu giao dịch nào): đoạn viết cho giao dịch khác (mua bán, tặng cho, vay, thuê mua, thuê khoán, …) → `transaction_mismatch`; đoạn chỉ áp dụng cho động sản trong khi hợp đồng là bất động sản → `object_mismatch`. **Chỉ loại bỏ**, không nới bất kỳ điều kiện nào |
| Hồ sơ hợp đồng | `contract_profile()` từ **tiêu đề hợp đồng** ("HỢP ĐỒNG THUÊ NHÀ TRỌ" → thuê / bất động sản); mơ hồ → `unknown` → không loại gì | |
| Đưa hồ sơ qua IPC | `schemas/reference_passages.py` (2 trường của `ReferenceDraft`, mô hình nội bộ, **không** phải API), `reference_draft.py`, `real_legal_rag_adapter.py` | Tiến trình con gửi id + hồ sơ; tiến trình cha áp quy tắc trên hàng do cha phục vụ (`reference_passages._check`) và ghi mã lý do vào telemetry |
| Cache văn bản theo review | `repositories/legal_vectors.py` | `load_evidence` không tải lại hàng văn bản đã có trong cùng repository (một repository = một review). Kết quả giống hệt; lỗi vẫn fail-closed và không bị cache |
| Telemetry truy xuất | `legal_rag_boundary.py` (`broker_read`: thao tác, kết quả, ms, review id), `mvp_contract_review.py` (`retrieval_error`: loại lỗi, kiểu ngoại lệ), `telemetry.review_tag`, `bounded_ai._RetrievalSession._handle` | Lần live sau sẽ biết chính xác lần đọc nào chậm hay bị bỏ |

Không đổi: `independent_citation_eligible`, xác minh nguồn, schema báo cáo/API, DB, model, RPM/TPM, limiter, screening, timeout.

## 3. Cần phê duyệt (chưa làm)
1. **Timeout truy xuất:** `LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS` 10 → **20** (≤ cận pha 20,75 s) để retry của repository hoàn tất được. Đây là cấu hình live. Rủi ro: một lượt truy xuất chậm tối đa thêm ~10 s, vẫn nằm trong hạn 600 s của review.
2. **Phần mở đầu, phương án A (bộ phân loại):** nhận diện có điều kiện câu chấp thuận chuẩn, dòng "địa danh, ngày…", "Số: …/HĐ…", tiêu đề bên và nhãn để trống/che. Nó thay đổi khi nào báo cáo bị `degraded`, thuộc phạm vi quyết định U1/U4 của chủ dự án.
3. **Phần mở đầu, phương án B (đơn vị screening):** coi phần mở đầu `substantive` là một đơn vị screening, giữ nguyên offset nguồn. Cần thêm mục ledger hoặc đặt `preamble.analysed=true`, tức **đổi hợp đồng Coverage Ledger/API** (schema 1.1, frontend).
4. **Gemini:** (a) sinh truy vấn song song có giới hạn (2) giữa các điều độc lập — không thêm request, chồng các lần chờ 504; (b) xen screening vào pass 1 khi chắc chắn đủ budget để rải 16 request ra quá 60 s — không thêm request, bỏ ~50 s chờ limiter; (c) xem lại timeout 30 s / 2 lần thử của sinh truy vấn sau khi có thêm mẫu; (d) bucket riêng cho `count_tokens` chỉ sau khi xác minh quota/semantics của Google.

## 4. Kết quả regression
- Test mới: `test_legal_relevance.py` (34), `test_cloud4h_retrieval_latency.py` (4), thêm 1 test hồ sơ trong `test_reference_passages.py`.
- Suite offline rộng (AI core, coverage, preamble, bridge, adapter, broker, an toàn DB, reference passages, schema/OpenAPI, `app/tests/ai`): **2074 đạt, 3 lỗi**. 3 lỗi là `test_legal_reasoning_risk_heldout` — **lỗi nền**, có y hệt trên HEAD sạch.
- Suite spawn thật (TEMP riêng + PSModulePath Windows PowerShell): `test_real_legal_rag_e2e`, `test_retrieval_ipc`, `test_coverage_ipc`, `test_child_authority`, `test_coverage_worker` — **119/119 đạt** (kể cả test hung-database lần này).
- `ruff` sạch. Frontend không đổi.

## 5. Tác động dự kiến tới chất lượng
- **Tập có nhãn (30 truy vấn, AI đề xuất, CHƯA được luật sư duyệt), đo trên pool gold ∪ hard-negative** (không phải precision@k của truy xuất):
  - Precision 0,573 → **0,781**.
  - Giữ 50/51 cặp gold. Cặp gold duy nhất mất: RQ-103, Điều 329 cho câu hỏi "chọn đặt cọc hay ký cược cho phòng trọ"; với hợp đồng thuê phòng đây là loại bỏ có chủ đích.
  - Loại 24/38 hard negative.
- **Cloud, truy xuất lexical thật** (dense cần embedding nên không đo): P@5 0,04 → 0,04, R@5 0,118 → 0,118; số hard negative trong top-5 1 → 0. Lexical đơn thuần quá yếu để kết luận.
- **Báo cáo live Cloud-4G.2:** quy tắc loại đúng 2/6 đoạn yếu (Điều 329 `object_mismatch`, Điều 448 `transaction_mismatch`); 4 đoạn còn lại giữ (Điều 481, Điều 18.2.g, Điều 18.2.d, Điều 477).
- Không tuyên bố độ chính xác tổng quát: tập nhỏ, nhãn chưa duyệt, hồ sơ hợp đồng dựa vào tiêu đề.

## 6. Tác động dự kiến tới độ trễ
- Đã làm:
  - Cache văn bản: bỏ tải lại BLDS/Luật Nhà ở ở các lượt truy xuất sau, ước tính −1 đến −5 s mỗi review; còn giảm khả năng chạm `read` 5 s.
  - Telemetry: không tự giảm độ trễ.
- Chờ duyệt:
  - Sinh truy vấn song song 2: −30 đến −90 s khi Gemini chậm hoặc 504, ≈ 0 khi nhanh.
  - Xen screening vào pass 1: ≈ −50 s.
  - Timeout truy xuất 20 s: không giảm thời gian nhưng tránh mất truy xuất.
- Tất cả là ước lượng từ **một** mẫu.

## 7. Rủi ro còn lại
- Hồ sơ hợp đồng lấy từ tiêu đề: tiêu đề lạ hoặc OCR sai thì `unknown` → không lọc (an toàn nhưng không cải thiện).
- Quy tắc dựa trên mẫu từ ngữ: một đoạn nêu bên bán và bên thuê cùng lúc vẫn được giữ; đoạn dẫn chiếu chéo (ví dụ Điều 468 lãi suất vay, áp dụng cho chậm trả) được giữ vì câu mở đầu không nêu giao dịch.
- Hard negative không nêu giao dịch (Điều 330 ký quỹ, Điều 357, Điều 481 trong ngữ cảnh hoàn cọc) vẫn qua: đó là liên quan theo **ý định truy vấn**, cần reranking ngữ nghĩa hoặc nhãn chuyên gia.
- Telemetry mới ghi thêm sự kiện mỗi lần đọc DB (không có nội dung), vẫn nằm trong giới hạn 5 MB/tiến trình.
- 504 từ Gemini và limiter vẫn như cũ cho đến khi các mục 3.4 được duyệt.

## 8. Benchmark cuối đề xuất (cần duyệt, chưa chạy)
- Cùng PDF đã che của Cloud-4G.2, **một** review, cùng cấu hình (screening 24, RPM 15, TPM 50.000), sau khi duyệt mục 3.1 (timeout 20 s).
- So với Cloud-4G.2:
  - số đoạn tham khảo và mã loại (`transaction_mismatch`/`object_mismatch`);
  - `broker_read` theo thao tác (tìm lần đọc chậm);
  - số `retrieval_error`;
  - tổng thời gian và chờ limiter.
- Nếu duyệt thêm mục 3.4a/b thì chạy riêng một lần nữa để không lẫn tác động.
- Không kết luận p50/p95 từ 1–2 mẫu.
