# Cloud-4H.1 — Ổn định hóa AI Review trước lần live cuối (offline)

Không gọi Gemini, không chạy worker, không tạo review Cloud, không sửa `.env`/migration/RLS/corpus/`independent_citation_eligible`/quota, không bỏ limiter hay guardrail, không commit.
Cơ sở: `CLOUD_4G2_LIVE_E2E.md`, `CLOUD_4H_QUALITY_PERFORMANCE.md`. Mọi con số "fake provider" chỉ chứng minh cơ chế, **không** phải độ trễ thật.

## 1. Thay đổi đã triển khai (so với Cloud-4H)

| Phase | Thay đổi | Tệp |
|---|---|---|
| 1 Preamble (phương án A) | Nhận diện **theo toàn bộ hình dạng dòng**: địa danh + ngày, "Số: …/HĐ…", nhãn bên và trường trống/che, câu chấp thuận hình thức ("… hai bên đồng ý ký kết hợp đồng thuê nhà trọ với các điều khoản như sau:"). Các dòng này được tách ra **trước** phép thử từ khóa; mọi dòng khác vẫn qua đủ phép thử | `services/coverage_preamble.py` |
| 2 Timeout | Cấu hình `LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS=20` đã **chuẩn bị** trong launcher tạm (không phải `.env`), dry-run xác nhận hợp lệ. Không đổi mã | `tmp\run_one_review_4g.ps1` |
| 3 Song song | Sinh truy vấn của tối đa 10 điều đầu với **tối đa 2 luồng**; mặc định 2, ép 1 → tuần tự. Khóa tạo client Gemini; khóa bộ đếm telemetry | `services/mvp_contract_review.py`, `gemini_legal_queries.py`, `telemetry.py` |
| 4 Chất lượng pháp lý | Không đổi mã mới; thêm hồi quy end-to-end với văn bản BLDS thật (Điều 329, 448, 481) | `tests/test_legal_relevance.py`, `tests/fixtures/legal_real/dieu_329_448_481_blds_2015.md` |

## 2. Preamble — nguyên nhân và cách sửa
- **Nguyên nhân (đã tái hiện ở Cloud-4H):** từ "đồng ý" trong câu chấp thuận chuẩn kích hoạt phép thử từ khóa → `substantive`; ngoài ra 6 dòng hành chính (ngày/địa danh, "Số:", tên bên, trường trống) không khớp mẫu "bằng chứng dương tính" → dù bỏ câu đó vẫn `unclassified` → `degraded`.
- **Sửa:** nhận diện từng dòng bằng toàn bộ hình dạng (không bằng từ khóa trong câu dài). Câu chấp thuận chỉ được coi là hình thức khi: là **cả dòng**, không có chữ số, đối tượng hợp đồng chỉ gồm từ "thuê/nhà/phòng/trọ/căn hộ/…", và sau khi bỏ cụm "đồng ý/thống nhất" không còn từ nào thuộc phép thử thực chất.
- **Vẫn `substantive`** (có test): số tiền (kể cả nằm trong câu chấp thuận), điều kiện đặt cọc, quyền/nghĩa vụ, điều kiện chấm dứt, "đồng ý" + cam kết, đối tượng hợp đồng không phải thuê/nhà (vd bảo lãnh vay), nội dung đi kèm sau câu chấp thuận.
- **Vẫn `unclassified` → giữ `degraded`:** dòng lạ ("Ghi chú: xem phụ lục"), phần mở đầu chỉ có câu chấp thuận (không có bằng chứng dương tính), căn cứ pháp lý (quyết định U4).
- Không đổi Coverage Ledger/API; không đặt `input_quality=acceptable` ngoài đường `quality_floor`.
- **Giới hạn:** kiểm bằng bản chép gần đúng của phần mở đầu Cloud-4G.2 (văn bản OCR thật không được lưu). Nếu OCR đọc khác (mất dấu, thêm ký tự), phần mở đầu có thể vẫn `unclassified` → `degraded` — hướng an toàn.

## 3. Độ an toàn của timeout truy xuất 20 s
- Repository: mỗi lần thử ≤ 10 s (connect 2 + write 2 + read 5 + pool 1), 2 lần thử, backoff ≤ 0,75 s ⇒ tối đa **20,75 s**. Cấu hình 20 s hợp lệ (`per_attempt ≤ timeout ≤ phase bound`); 9,9 s và 20,76 s bị từ chối (có test). Worker nhận ≤ 60 s.
- Cửa sổ của cuộc gọi bị **kẹp** bởi hạn của lần thử và hạn của job: một read 20 s không sống quá hạn lần thử (test: hạn 0,3 s → trả về < 2 s).
- Hủy: một read treo không thể hủy giữa chừng; nó bị **bỏ** (kết quả không bao giờ đến được review nào), chạy trong thread daemon tự dừng theo phase timeout của httpx (≤ 0,75 s sau cửa sổ 20 s), được theo dõi (`_hung_calls`), phiên truy xuất **đóng ngay** (`RETRIEVAL_UNAVAILABLE` cho mọi lần sau), và từ 4 lần treo trở lên mọi phiên đều dừng truy xuất. Không giữ lease: hạn job vẫn được kiểm ở mỗi bước.
- Trung thực: mã cố định `RETRIEVAL_DEADLINE` → điều khoản mang cờ "tra cứu tạm thời không khả dụng"; báo cáo không nói "không có tài liệu" như một kết luận.
- **Giới hạn đã biết:** phase timeout của httpx không chặn kiểu "slow-drip" (ghi trong mã gốc). Không có blocker: timeout 20 s phù hợp deadline phase và khả năng bỏ tác vụ; không nới giới hạn nào khác. `LEGAL_RAG_DB_*` giữ nguyên.

## 4. Song song hóa sinh truy vấn — bằng chứng đúng đắn
Chỉ làm sau khi chứng minh được (offline) từng điều kiện:
1. **Không tăng request:** chỉ sinh trước cho điều mà luồng tuần tự cũng chắc chắn sinh (ngân sách 30 truy vấn, mỗi lần sinh ≤ 3 truy vấn ⇒ điều thứ k luôn còn ngân sách khi k·3 < 30, tức 10 điều đầu). Test: số lần gọi và số request giống hệt (16 → 16; 504 hoặc timeout hai điều: 18 → 18).
2. **Báo cáo giống hệt** luồng tuần tự (so sánh toàn bộ `items`), kể cả khi điều đến sau xong trước, khi một điều lỗi, và khi định danh trả về sai.
3. **Không trộn truy vấn:** mỗi truy vấn chứa đúng mã điều của nó; kết quả gom theo thứ tự điều.
4. **Ngân sách theo thứ tự điều**, không theo thứ tự hoàn tất; điều 11–12 không bị sinh trong cả hai luồng.
5. **Lỗi cô lập:** `QueryGenerationError` chỉ gắn cờ điều đó (`QUERY_GENERATION_PROVIDER_UNAVAILABLE`), các điều khác giữ nguyên; lỗi bất ngờ vẫn dừng review như trước (được raise đúng lượt điều đó).
6. **Retry:** mỗi lỗi 504/timeout tốn đúng 1 request thêm, như tuần tự; hết retry → cờ và không mất điều khác.
7. **Limiter:** với RPM 4 và đồng hồ ảo, không có cửa sổ 60 s nào chứa quá 4 lượt cho phép, với 1 hoặc 2 luồng; semaphore concurrency = 2 của runtime vẫn áp dụng. Không đổi RPM/TPM/model.
8. **Telemetry chính xác:** luồng con thừa hưởng review scope; số cuộc gọi, retry, lỗi khớp từng request; khóa tránh mất đếm.
9. Hủy: `ThreadPoolExecutor` đóng khi thoát; tiến trình con vẫn bị cha dừng theo hạn review.
10. Client Gemini được tạo một lần (khóa).
Mô phỏng (fake provider): fast 0,58 s → 0,11 s; slow 1,98 s → 0,98 s; 504×2 1,28 s → 0,64 s; timeout×2 1,17 s → 0,59 s; **số request bằng nhau trong mọi kịch bản**.
Không áp dụng cho: pass 2 (sàng lọc) — vẫn tuần tự; điều thứ 11 trở đi.

## 5. Chất lượng tài liệu tham khảo
- Hợp đồng thuê phòng + văn bản thật BLDS 329/448/481: giữ **481** (trả tiền thuê), loại **329** (`object_mismatch`) và **448** (`transaction_mismatch`).
- Tiêu đề thiếu/mơ hồ ("BIÊN BẢN…", "HỢP ĐỒNG"): quy tắc **không lọc** (cả ba còn, nhãn `not_verified`), không kết luận.
- Hợp đồng mua bán: ngược lại (448 giữ, 481 loại). Quy tắc không chứa số điều nào (test quét mã + đổi số điều vẫn cùng kết quả).
- Nguồn gốc/trạng thái xác minh không đổi: `applicability=not_verified`, `source_check=source_snapshot_checked`, `legal_references=[]`, `independent_citation_eligible` không bị đọc/đổi.

## 6. Kết quả regression
- **Offline rộng** (AI core, coverage/preamble, bridge, adapter, broker, an toàn DB, reference passages, relevance, concurrency, timeout, telemetry, schema/OpenAPI): **2136 đạt, 3 lỗi**. 3 lỗi là `test_legal_reasoning_risk_heldout` — **lỗi nền** có sẵn trên HEAD sạch, không liên quan.
- **Tiến trình con/worker thật** (TEMP riêng + PSModulePath Windows PowerShell): `test_real_legal_rag_e2e`, `test_retrieval_ipc`, `test_coverage_ipc`, `test_child_authority`, `test_coverage_worker`, `test_contract_worker`, `test_review_provenance`, `test_ocr_review_adapter` — **192/192 đạt** (lần này cả hai test thời gian từng lỗi nền đều đạt).
- Test mới Cloud-4H.1: preamble +30, relevance +4, concurrency 26, timeout 6. `ruff`, `git diff --check` sạch; frontend không đổi (`tsc`, `eslint`, 128/128 test đạt).
- **Lỗi nền khác (chưa chạy lại lần này):** ~156 lỗi của bộ test đầy đủ khi chạy dưới Git Bash là do môi trường (thư mục tạm/ACL, PSModulePath), đã chứng minh ở Cloud-4G.1.

## 7. Độ trễ dự kiến (độ bất định cao: một mẫu live + fake provider)
- Cloud-4G.2: 313 s (sinh truy vấn ≈ 121 s do 3 lỗi 504 ≈ 29 s mỗi lần, chờ limiter 49,8 s, DB ≈ 29 s).
- Song song 2: chồng các lần chờ 504 giữa 2 điều ⇒ ước lượng −30…−60 s **khi Gemini trả 504 như lần trước**; ≈ −5…−15 s khi Gemini nhanh. Không giảm số request.
- Timeout 20 s: không nhanh hơn; tránh mất truy xuất Điều 6.
- Chờ limiter 49,8 s **chưa giảm** (pass 2 vẫn dồn 16 request trong ~10 s). Đề xuất riêng (chưa làm): xen kẽ/giãn screening — cần quyết định vì đổi thứ tự pass.
- Không kết luận p50/p95; mục tiêu 60–120 s có thể **không đạt** nếu Gemini tiếp tục trả 504.

## 8. Blocker thật sự còn lại
Không có blocker chặn lần live cuối. Còn lại:
1. Chờ limiter ~50 s (nếu muốn nhanh hơn cần thay đổi thứ tự pass — chưa duyệt).
2. Gemini 504 ngoài tầm kiểm soát (giảm tác động nhờ song song, không loại bỏ).
3. Phần mở đầu thật phụ thuộc OCR (xem mục 2): có thể vẫn `degraded`.
4. Chưa xác minh live: song song trong tiến trình con thật, timeout 20 s với DB thật, link `thuvienphapluat.vn` mở bằng trình duyệt thường.
5. Không có trần cứng tổng request/chi phí.

## 9. Release readiness

**Phạm vi diff (nhánh `integration/frontend`, chưa commit):**
- Thuộc dự án: toàn bộ thay đổi Cloud-4B → 4H.1 (luồng review frontend; cấu hình + telemetry; reference passages; quan hệ chế định; preamble; song song truy vấn; tài liệu và artifact schema/OpenAPI chỉ thêm; fixture luật nguyên văn đã đối chiếu Công báo).
- **Không thuộc phạm vi, không động tới:** `.gitignore` (thêm `.playwright-cli/`), `.claude/`, `.mcp.json`, `graphify-out/`. Quét bí mật trên tệp đổi/mới: sạch (đã đổi chuỗi giả trong một test để máy quét không báo nhầm). Không có `.env` trong diff.
- Cảnh báo LF/CRLF của git: chỉ cảnh báo định dạng.

**Lỗi test:** không có lỗi mới. Lỗi nền: 3 test `risk_heldout` (có trên HEAD sạch); nhóm lỗi do môi trường chạy test dưới Git Bash (đã giải thích và vượt qua bằng TEMP riêng).

**Rủi ro chấp nhận được cho demo:** báo cáo có thể vẫn `needs_attention` nếu OCR đọc phần mở đầu khác; vài đoạn tham khảo liên quan theo ý định truy vấn nhưng không nêu giao dịch vẫn qua; không có trần cứng request/chi phí; link nguồn chưa bấm thử bằng trình duyệt thường.

**Còn chặn demo:** không có.

### Checklist một lần live cuối (cần phê duyệt riêng; KHÔNG chạy trước đó)
1. Phê duyệt bằng văn bản: tạo **1 contract + 1 review**, gọi Gemini có phí **không trần cứng**, budget sàng lọc 24, RPM 15 / TPM 50.000 (chủ dự án giữ xác nhận quota), `LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS=20`, telemetry cục bộ 7 ngày.
2. Preflight chỉ đọc: SHA-256 PDF `a050a775…`, 2 trang, nội dung đã che (xem lại ảnh); project `fntb…`; `open_jobs=0`; không có worker/API; `dryrun_4h1.ps1` in `retrieval timeout 20.0`, `expected_settings` 24/15/50.000; 4 model khả dụng (`models.get`); 0 chunk `independent_citation_eligible`.
3. Khởi động API + frontend loopback, Chrome đã đăng nhập; **một** lần bấm tải lên → đúng 1 contract, 1 review, 1 job `queued`.
4. Worker **một** chu kỳ: `powershell -File tmp/run_one_review_4g.ps1` (không `--loop`, không retry, `REVIEW_MAX_ATTEMPTS=1`). Dừng nếu quá 600 s hoặc `AI_CHILD_CONFIG_MISMATCH`.
5. Kiểm tra: (a) preamble: `input_quality` và lý do nếu vẫn `degraded`; (b) `reference_passages` + mã loại `transaction_mismatch`/`object_mismatch` (Điều 329/448 phải không còn nếu được truy xuất); (c) telemetry: `query_generation_parallel`, `clause_generate`, `broker_read` (thao tác chậm), `retrieval_error`, số request theo operation (kỳ vọng ≈ 48, **không tăng**), tổng chờ limiter, 504; (d) ledger 8/8; (e) frontend khớp.
6. So sánh với Cloud-4G.2 (313 s; 48 request; 6 đoạn, 2 yếu; 49,8 s chờ limiter): một mẫu, **không** kết luận p50/p95.
7. Sau chạy: tắt API/dev server/Chrome; đối chiếu bất biến DB (reviews/contracts +1, 0 job mở, corpus không đổi).
