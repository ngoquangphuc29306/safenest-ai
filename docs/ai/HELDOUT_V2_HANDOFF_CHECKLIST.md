# Held-out v2: checklist bàn giao và quy trình Task 13

**Trạng thái (preflight 2026-11-03): chưa có dataset. G5b BLOCKED.** Tài liệu này chỉ lập checklist và quy trình. Không có case nào được tạo, không có `FROZEN_SHA256`, không có lần đo nào đã chạy.

Tham chiếu: [README held-out](../../backend/app/tests/ai/fixtures/risk_heldout_v2/README.md) · [giao thức đánh giá](HELDOUT_V2_EVALUATION_PROTOCOL.md) · [báo cáo Phase 1](PHASE_1_CONTRACT_RISK_REPORT.md) · Task 13 trong [plan](../superpowers/plans/2026-11-02-phase1-evidence-grounded-risk.md).

## 1. Kết quả preflight

| Kiểm tra (chỉ đọc) | Kết quả |
|---|---|
| `cases.jsonl`, `FROZEN_SHA256` | **Không có**. Thư mục chỉ có `README.md`, `schema.json` |
| `schema.json` khớp model; ví dụ README hợp lệ; loader và kiểm tra hash | `test_risk_heldout_v2.py`: 37 passed, 1 skipped (skip chủ đích: dataset chưa được giao) |
| Harness đo | `test_risk_heldout_v2_eval.py`: 64 passed |
| CLI ở đường dẫn thật | Thoát mã 2: “Bộ held-out chưa được giao… G5b chưa đạt”. Không in số liệu |
| Lệnh kiểm tra trong README mục 5 | Báo `FileNotFoundError` vì chưa có tệp (đúng kỳ vọng) |
| `pipeline_fingerprint` hiện tại (`harness task11-1`) | `d1073c7be61a2cfbb78bef6a096eff952d8c609bd7dc867243edcc07981ac231` |
| SHA-256 file legacy | `d0c6f5b4…3a43f`, không đổi |
| Thư mục fixture | Chưa theo dõi bởi git, không bị ignore; `cases.jsonl` sẽ hiện là file chưa theo dõi (không commit) |
| Python / venv | 3.12.10, `.venv` hoạt động |

Fingerprint trên là mốc để so: nếu mã pipeline đổi giữa preflight và lần đo baseline thì fingerprint khác và phải giải thích.

## 2. Nhóm đánh giá độc lập cần cung cấp

Người viết và gán nhãn **không** được đọc mã renderer, prompt, quy tắc chọn hay bộ tách câu, **không** sao chép điều khoản từ repo, bộ test, báo cáo hay ví dụ trong README, và **không** dùng dữ liệu cá nhân thật (dùng tên giả hoặc “Bên A/Bên B”).

| # | Cần cung cấp | Chi tiết |
|---|---|---|
| 1 | `cases.jsonl` | Khoảng 30 case, mỗi dòng một JSON, đúng `schema.json`; trường lạ bị từ chối |
| 2 | Phân bổ tối thiểu (README mục 3) | ≥5 `normal` (`no_risk: true`); ≥4 phủ định; ≥4 ngoại lệ (trong câu và dẫn chiếu), trong đó ≥1 dẫn chiếu tới điều **không có** trong `clauses` (`not_found`); ≥4 điều kiện ở câu kế bên; ≥3 điều khoản hai trang (`segments`) có đủ **điều kiện, phủ định và ngoại lệ**, hiện tượng `condition_cross_page`; ≥3 case Bên A/Bên B với vai trò khác nhau; ≥3 từ ngữ mơ hồ hoặc mâu thuẫn; mỗi nhóm trong 8 nhóm chủ đề có ≥1 case |
| 3 | `condition_cross_window` | **Khuyến nghị tối thiểu 3 case** (README mục 3): điều khoản dài có điều kiện, phủ định hoặc ngoại lệ nằm cách câu rủi ro hơn một câu, để hiện tượng này được đo riêng |
| 4 | Nhãn đầy đủ | Mỗi `risky_unit`: `start`/`end` bao trọn câu hoặc ý, `severity`, **mọi** `acceptable_risk_types` hợp lý, `qualifier_spans`, `references`; offset theo ký tự Unicode trên văn bản NFC của điều khoản mục tiêu (hai trang nối bằng đúng một `\n`) |
| 5 | Kết quả tự kiểm | Lệnh README mục 5 in `N cases OK` |
| 6 | **SHA-256 của `cases.jsonl` do nhóm tự tính và gửi qua kênh riêng** (tin nhắn hoặc ticket, không chỉ nằm trong repo) | Dùng làm đối chiếu độc lập ở mục 3 bước 3 |
| 7 | Cam kết | Không sao chép từ repo; không dữ liệu cá nhân; không sửa tệp sau khi gửi hash; ai là `author` của từng case |
| 8 | Đã chốt, không cần cung cấp | Cách đọc `qualifier_preservation` (mục 4); nhóm chỉ cần biết để viết đủ unit có qualifier |

## 3. Điều kiện mở G5b

Tất cả phải đúng **trước** lần đo đầu tiên:

1. `cases.jsonl` có mặt trong thư mục fixture và `load_cases` đọc được toàn bộ (không dòng nào lỗi). Lỗi schema thì **trả lại người gán nhãn**; AI Engine không tự sửa nhãn.
2. Phân bổ tối thiểu (mục 2, dòng 2) được kiểm tra bằng đếm trên chính tệp. Hiện **chưa có công cụ** kiểm tra phân bổ; việc đếm sẽ làm bằng một lệnh đọc-chỉ riêng lúc nhận dữ liệu và chỉ **báo cáo** thiếu hụt, không sửa nhãn.
3. SHA-256 của tệp (tính lại tại chỗ) **trùng** hash nhóm đánh giá đã gửi qua kênh riêng.
4. Chỉ khi đã trùng, `FROZEN_SHA256` mới được ghi với **chữ hex thường** (xem cảnh báo dưới) và hash được ghi vào báo cáo Phase 1 trước lần đo.
5. Người dùng xác nhận trước lần đo: không có thay đổi mã pipeline chưa được ghi nhận (so `pipeline_fingerprint`). Cách đọc `qualifier_preservation` đã được chốt ở mục 4.

**Cảnh báo đã kiểm chứng (README đã được sửa).** `Get-FileHash` trả chữ **HOA**; harness so sánh trực tiếp với chữ thường nên hash HOA bị từ chối (`hash_mismatch`). Đã thử trong thư mục tạm: chữ thường được chấp nhận, chữ HOA bị từ chối. README mục 6 nay yêu cầu `.Hash.ToLower()`. Việc cho phép so sánh không phân biệt hoa thường là thay đổi mã và chưa làm; nếu muốn thì cần phê duyệt riêng.

## 4. Quyết định đã chốt trước lần đo đầu: `qualifier_preservation`

Áp cho tiêu chí “giữ ngữ cảnh 100% với qualifier trong cùng unit” (spec mục 11, điều kiện 4; Task 13 bước 4). Định nghĩa metric **không đổi** (spec 9.4): chỉ tính trên các unit có qualifier **và đã có rủi ro được gán**. Ở baseline `v1_unavailable` nhánh tất định chỉ phát hiện `price_change` qua từ khóa, nên mẫu số có thể rất nhỏ hoặc bằng 0.

- Các unit có qualifier nhưng không được gán rủi ro được báo **riêng** (`units_with_qualifiers_unassigned`) như bỏ sót, không gộp vào chỉ số.
- Mẫu số 0: **NOT EVALUABLE**.
- Mẫu số 1 đến 4: **INSUFFICIENT EVIDENCE**, kể cả khi tỷ lệ là 100%.
- Mẫu số ≥ 5: đọc tỷ lệ; dưới 100% thì áp quy tắc BLOCKED của Task 13.
- Ngưỡng 5 là tiêu chí bổ sung được duyệt trước evaluation, không sửa định nghĩa metric. NOT EVALUABLE và INSUFFICIENT EVIDENCE không bao giờ được ghi là “đạt 100%”.
- Hiện `rates()` chỉ in `n`, `of`, `value` (`null` khi mẫu số 0) và chưa tự gắn nhãn NOT EVALUABLE / INSUFFICIENT EVIDENCE; nhãn do báo cáo gắn theo quy tắc này. Không đổi mã harness.

## 5. Các bước Task 13 sau khi đủ dữ liệu

Từ `backend`, `PYTHON_DOTENV_DISABLED=1`. Dừng và báo ngay nếu bất kỳ bước nào thất bại.

1. **Xác thực.** Chạy lệnh README mục 5 (`load_cases`). Lỗi schema: trả lại người gán nhãn, dừng. Không sửa nhãn.
2. **Kiểm tra phân bổ và hash** (mục 3, điều 2–3). Thiếu hụt phân bổ hoặc hash lệch: dừng, báo người dùng.
3. **Đóng băng** (chỉ khi hash tính lại trùng hash độc lập của nhóm). Ghi `FROZEN_SHA256` bằng chữ hex thường, ví dụ `(Get-FileHash app/tests/ai/fixtures/risk_heldout_v2/cases.jsonl -Algorithm SHA256).Hash.ToLower() | Set-Content app/tests/ai/fixtures/risk_heldout_v2/FROZEN_SHA256`. Ghi hash và `pipeline_fingerprint` vào báo cáo **trước** khi đo.
4. **Chạy baseline một lần, chế độ `v1_unavailable`**, kết quả ghi bất biến:
   `.\.venv\Scripts\python.exe -m scripts.risk_heldout_v2 --cases app/tests/ai/fixtures/risk_heldout_v2/cases.jsonl --out <đường dẫn mới>`
   **`--out` là bắt buộc** (plan Task 13 đã được đồng bộ): file chỉ được tạo mới, không bao giờ ghi đè. Đề xuất đường dẫn: `docs/ai/HELDOUT_V2_BASELINE_v1_unavailable.json`. CLI tự từ chối nếu hash không khớp.
5. **Đọc kết quả** theo giao thức: phát hiện (recall, sai loại, nhắc thừa), `qualifier_preservation` kèm `n` và phần chưa gán, tiêu đề (`heading_unit_miss_rate`), độ đầy đủ kỹ thuật tách riêng (mọi điều khoản sẽ là `incomplete: no_reasoner`), bảng theo hiện tượng (kể cả hiện tượng không có case).
6. **Áp tiêu chí** theo quy tắc đã chốt ở mục 4 (NOT EVALUABLE / INSUFFICIENT EVIDENCE / ≥ 5). Nếu “giữ ngữ cảnh” dưới 100% với qualifier trong cùng unit và mẫu số ≥ 5: kết luận **BLOCKED**, phân tích nguyên nhân trong báo cáo, **không chỉnh bộ tách hay danh mục trong cùng lượt**. Nếu sau đó có chỉnh, lượt đo kế tiếp không còn là held-out.
7. **Cập nhật** `docs/ai/PHASE_1_CONTRACT_RISK_REPORT.md`: dán JSON baseline (kèm cỡ mẫu và tên chế độ), ghi rõ đây là baseline của nhánh tất định khi v1 không có kết quả; `v1_replay` vẫn chưa đo. Cập nhật kết luận theo spec 11. Chạy lại quality gate (product, legacy, toàn bộ, Ruff, `pip check`, `git diff --check`) và ledger.
8. **Dừng** để người dùng review. Không bắt đầu Phase 2.

Không thuộc Task 13 và cần phê duyệt riêng: `v1_replay` (cần output v1 ghi từ lần chạy live được duyệt), so sánh `WINDOW_PROPOSAL_FRACTION` 1.0 và 0.6 (cần dataset đóng băng **và** reasoner được duyệt), chấm false acceptance hiển thị bằng người đánh giá, và cập nhật hai live script.

## 6. Điều kiện dừng

- Dataset thiếu, không qua `load_cases`, hash không trùng, hoặc thiếu phân bổ tối thiểu: **dừng**, G5b vẫn BLOCKED.
- Phát hiện case chép từ repo hoặc có dữ liệu cá nhân: trả lại nhóm đánh giá, không dùng.
- Bất kỳ yêu cầu sửa nhãn nào từ phía AI Engine: không thực hiện.
- Sau khi đã ghi baseline, mọi chỉnh sửa mã hoặc danh mục làm lần đo sau không còn là held-out.
