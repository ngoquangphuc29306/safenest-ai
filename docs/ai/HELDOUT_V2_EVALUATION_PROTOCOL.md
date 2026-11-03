# Held-out v2: giao thức đánh giá

Trạng thái: **hạ tầng đo đã có; bộ dữ liệu held-out chưa được giao và chưa được đóng băng**, nên chưa có số liệu nào và G5b chưa đạt.

## 1. Việc ai làm

| Việc | Ai |
|---|---|
| Viết case, gán nhãn `gold`, chọn `acceptable_risk_types` | Nhóm đánh giá, độc lập (xem `app/tests/ai/fixtures/risk_heldout_v2/README.md`) |
| Đặt `cases.jsonl` cạnh `schema.json` và ghi `FROZEN_SHA256` (SHA-256 của file) **trước** lần đo đầu tiên | Nhóm đánh giá |
| Chạy đo, ghi baseline, báo cáo | AI Engine |
| Tạo, sinh, sửa hoặc gán nhãn case | **Không ai trong AI Engine** |

Test trong repo dùng case tự dựng để kiểm tra từng quy tắc đo. Chúng không phải held-out và không nói gì về chất lượng hệ thống.

## 2. Điều kiện chạy

`python -m scripts.risk_heldout_v2 --cases PATH` từ chối chạy (mã thoát 2, không in số liệu) khi:
- không có `cases.jsonl`: “Bộ held-out chưa được giao”;
- không có `FROZEN_SHA256` cạnh file;
- hash không khớp (bộ case đã bị đổi sau khi đóng băng);
- chế độ `v1_replay` mà thiếu `--v1-outputs`: “chưa có dữ liệu v1”. Hệ thống không tự tạo dữ liệu thay thế.

Pipeline không bao giờ đọc `gold`. Chỉ phần tính chỉ số mới đọc.

## 3. Baseline phải được ghi trước khi tối ưu

1. Đóng băng bộ case: nhóm đánh giá tự tính SHA-256 và gửi qua kênh riêng; AI Engine tính lại, **chỉ khi trùng** mới ghi `FROZEN_SHA256` (hex **chữ thường**: `(Get-FileHash <tệp> -Algorithm SHA256).Hash.ToLower()` (`Get-FileHash` trả chữ HOA và harness từ chối chữ HOA)), rồi ghi hash vào báo cáo.
2. Chạy baseline **bắt buộc có `--out PATH`**, một lần. File đầu ra chỉ được tạo mới, không bao giờ ghi đè.
3. Kết quả mang `cases_sha256`, `pipeline_fingerprint`, `mode`, `harness_version`. `cases_sha256` là hash của đúng các byte đã được nạp: file chỉ được đọc một lần, hash được kiểm tra, hash được ghi và văn bản được phân tích đều lấy từ cùng các byte đó.
4. **Chỉ sau đó** mới được đổi prompt, heuristic, hệ số cửa sổ hoặc cách chọn rủi ro. Mọi lần chạy sau có fingerprint khác, nên thay đổi nhìn thấy được. Không tinh chỉnh theo kết quả held-out rồi báo lại như baseline.

## 4. Chế độ

| Chế độ | Ý nghĩa | Trạng thái |
|---|---|---|
| `v1_unavailable` | Query Generator v1 báo `provider_unavailable`; chủ đề chỉ đến từ quét từ khóa (gồm `price_change`). Không Gemini. Mọi điều khoản `incomplete: no_reasoner`. | Chạy được, baseline chính |
| `v1_replay` | Phát lại output v1 đã ghi từ lần chạy live được duyệt | Cần dữ liệu chưa có |
| Có reasoner (screening thật) | `run_case(..., reasoner=...)`, `compare_proposal_fractions` | Chỉ qua mã, với reasoner do người gọi cung cấp; CLI không gọi Gemini. Chạy live cần phê duyệt riêng |

## 5. Chỉ số

**Tách bạch hai loại.** Độ đầy đủ kỹ thuật của sàng lọc (`complete` / `incomplete`) **không** phải độ đúng của phát hiện. Một điều khoản có thể `complete` mà vẫn bỏ sót; `complete_but_missed` đếm đúng trường hợp đó.

Phát hiện (chỉ từ `ClauseTrace`, không từ vùng hiển thị):
- `must_flag_recall`, `must_flag_missed_rate`: unit `must_flag` được gán ít nhất một rủi ro. Mỗi rủi ro gán cho tối đa một unit (giao dài nhất, hoà thì unit đứng trước). Rủi ro bị bỏ (`risk_cap`, `spans_exceeded`) không được gán.
- `wrong_type_rate`: `trace.risk_type` ngoài `acceptable_risk_types`.
- `over_flag_rate` (nhắc thừa): rủi ro không gán vào unit nào, hoặc thuộc case `no_risk`; `no_risk_case_flag_rate`.
- `heading_unit_miss_rate`: unit `must_flag` nằm trong phần tiêu đề (`title_end`) bị bỏ sót. Đây là cách đo lỗi tiêu đề mà không cần nhãn mới.

Ngữ cảnh và nguồn (vùng hiển thị):
- `qualifier_preservation`: trong unit có rủi ro gán vào và có `qualifier_spans`, tỷ lệ mà hợp `source_spans` của rủi ro đó bao trọn mọi qualifier. Unit có qualifier nhưng không có rủi ro được tách ra (`units_with_qualifiers_unassigned`), không bị che giấu. `widened_to_clause` cho biết bao nhiêu phần đến từ việc hiển thị cả điều khoản.
- `provenance_exact_rate`: mọi span hiển thị khớp đúng văn bản, trang và hash của segment nguồn.

Sàng lọc kỹ thuật (mọi điều khoản trong mỗi report): `screening_complete_rate`, `incomplete_rate_by_reason` (gồm `unit_too_long`, `budget_exhausted`, `provider_error`, `items_rejected`, `no_reasoner`), `clauses_windowed`, `windows_total` / `windows_completed`.

Chi phí mỗi report (giá trị quan sát, không bị kẹp): `requests_used`, `input_tokens_used`, `output_tokens_used`, `requests_max_per_report`, `reports_with_budget_violation`.

Mọi tỷ lệ in kèm `n` và `of`; mẫu số rỗng cho `value: null`. Với cỡ mẫu nhỏ, báo số đếm, không suy rộng.

**Cách đọc ba chỉ số hay bị hiểu nhầm:**
- `must_flag_recall` đo hệ thống có gắn một rủi ro **vào đúng vùng** (unit) hay không. Nó **không** nói `risk_type` đúng. Một rủi ro sai loại vẫn được tính là đã phát hiện vùng đó.
- `wrong_type_rate` là chỉ số riêng cho độ đúng của `risk_type` trên các rủi ro đã gán vào unit. Phải đọc cùng recall, không thay thế nhau.
- `qualifier_preservation` đo qualifier có **hiện diện trong các span được hiển thị** hay không (theo vị trí). Nó chưa phải độ đúng ngữ nghĩa: người đọc có hiểu đúng điều kiện, phủ định hay ngoại lệ hay không cần người đánh giá.

**Cách đọc `qualifier_preservation` (chốt trước evaluation).** Chỉ số giữ đúng định nghĩa 9.4: mẫu số là các unit có qualifier **và đã có rủi ro được gán**. Các unit có qualifier nhưng không được gán rủi ro **không** nằm trong mẫu số mà được báo riêng ở `units_with_qualifiers_unassigned`, như bỏ sót. Quy tắc đọc:

| Mẫu số | Nhãn trong báo cáo |
|---|---|
| 0 | **NOT EVALUABLE** |
| 1 đến 4 | **INSUFFICIENT EVIDENCE**, kể cả khi tỷ lệ là 100% |
| ≥ 5 | đọc tỷ lệ; dưới 100% thì áp quy tắc BLOCKED của Task 13 |

Ngưỡng 5 là tiêu chí bổ sung được duyệt **trước** evaluation, không phải thay đổi định nghĩa metric. Hai nhãn đầu không bao giờ được ghi là “đạt 100%”. Hiện `rates()` chỉ in `n`, `of`, `value` (`null` khi mẫu số 0) và chưa tự gắn nhãn NOT EVALUABLE / INSUFFICIENT EVIDENCE; nhãn do báo cáo gắn theo quy tắc này. Không đổi mã harness.

## 6. Phân rã theo hiện tượng

Bảng `by_phenomenon` luôn liệt kê **mọi** hiện tượng, kể cả hiện tượng chưa có case (`cases: 0`), để không ai đọc nhầm thiếu dữ liệu thành kết quả tốt. Đặc biệt (khuyến nghị bộ dữ liệu có ít nhất 3 case `condition_cross_window`): `condition_cross_window`, `condition_cross_page`, `negation`, `exception_inline`, `exception_reference_present`, `exception_reference_absent`. Case có nhiều hiện tượng được tính ở từng hiện tượng; tổng chung chỉ tính một lần.

## 7. So sánh `WINDOW_PROPOSAL_FRACTION` 1.0 và 0.6

Có hai đường, và kết quả luôn ghi `evaluation`:

| Hàm | `evaluation` | Nguồn case | `cases_sha256` |
|---|---|---|---|
| `compare_frozen_proposal_fractions(cases_path, make_reasoner, ...)` | `frozen` | chỉ từ `cases.jsonl` có `FROZEN_SHA256` khớp (`load_frozen_cases`) | hash của chính các byte đã nạp |
| `compare_proposal_fractions(cases, make_reasoner, ...)` | `synthetic` | case do người gọi dựng (test, kiểm tra cơ chế) | `null`, không nhận tham số hash; kèm `warning` “not a frozen evaluation” |

Chỉ kết quả `frozen` được dùng làm số liệu báo cáo. Đường `frozen` từ chối trước khi tạo reasoner khi dataset thiếu (`not_delivered`), chưa đóng băng (`not_frozen`) hoặc hash không khớp / file bị sửa sau khi đóng băng (`hash_mismatch`) với `FrozenDatasetError`.

Điều kiện đo giống nhau: cùng bộ case, cùng `ScreeningLimits`, cùng trần input mỗi request; reasoner mới cho mỗi case; chỉ khác hệ số; giá trị gốc luôn được khôi phục, kể cả khi lỗi. Cần một reasoner thật (hoặc phát lại đã duyệt). Nhánh tất định không có cửa sổ, nên hàm từ chối.

## 7b. Phạm vi của `pipeline_fingerprint`

Fingerprint là hash của **16 file** có thể làm đổi dự đoán hoặc kết quả sàng lọc trên đường được đánh giá, cộng với chính harness: tách điều khoản và lập truy vấn (`contract_legal_retrieval`, `legal_query_planning`, `semantic_legal_query_planning` và bản `_lite`, `gemini_semantic_query_planner` và bản `_lite`, `gemini_legal_queries`), service và các hàm phụ trợ (`mvp_contract_review`, `clause_screening`, `contract_risk_presentation`, `legal_reasoning_mvp`, `screening_budget`), prompt/validation của reasoner (`gemini_legal_reasoning`) và các DTO dùng chung.

Không phải hash của cả repo và không phải hệ thống quản lý phiên bản. Các module được import nhưng **không thể đổi kết quả** (cấu hình, rate limiting, Supabase, embedding, mô hình và dịch vụ corpus/retrieval, vì harness dùng retrieval rỗng) nằm trong `_FINGERPRINT_EXCLUDED`, mỗi module kèm lý do. Một test đi theo các import của service và harness: mọi module `app.*` được import phải nằm trong danh sách được hash hoặc trong danh sách loại trừ, nên một import mới sẽ làm test fail cho đến khi có người quyết định nó thuộc nhóm nào. Thay đổi nội dung của bất kỳ file được hash nào đều làm fingerprint đổi (test cho từng file).

## 8. Giới hạn

- Chưa có dữ liệu thật: mọi số trong test là số của case tự dựng.
- Nhánh tất định chỉ phát hiện `price_change` qua từ khóa khi v1 không có kết quả; đó là baseline, không phải mục tiêu.
- Giá trị của Gemini và của Full-Clause Screening chưa đo được cho đến khi có dữ liệu đóng băng và một lần chạy được duyệt.
- Rubric “nhắc sai nghĩa” (false acceptance hiển thị) cần người đánh giá, chưa nằm trong harness.
