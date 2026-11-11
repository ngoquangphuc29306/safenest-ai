# Cloud-5.6 — Baseline ổn định AI Review (W1-T0)

Nguồn: `origin/dev` **`51ea37262f751b59004502a196b4d6638603df3e`** (đã gồm PR #12). Chỉ đọc, chạy test cục bộ và Docker với khóa giả. **Không gọi Gemini, không đọc database, không deploy.** Kết quả end-to-end của AI trên staging vẫn **chưa biết** cho tới khi chạy review có phê duyệt (W1-T5).

## 1. Provenance
| Mục | Giá trị |
|---|---|
| Commit kiểm tra | `51ea372` (merge PR #12) |
| PR đã vào `dev` từ lần staging trước | #10 (Docker workspace), #11 (gộp block điều khoản), #12 (uncertain spans toàn tài liệu) |
| SHA mà Render đang chạy | **CHƯA XÁC MINH** — cần chủ dự án đối chiếu trên Render Dashboard (Events/Deploy) với `51ea372` |
| Log lỗi staging gần nhất | **KHÔNG ĐƯỢC CUNG CẤP** trong lượt này, nên chưa phân loại theo phase từ log thật |

## 2. Tái hiện offline hai lỗi cũ (dữ liệu tổng hợp)
| Lỗi | Trên `b6fe9f6` (trước PR #11/#12) | Trên `51ea372` |
|---|---|---|
| `ContractClauseLimitExceeded` với hợp đồng 4 điều khoản, mỗi dòng in là một block OCR | tái hiện (test hồi quy PR #11 thất bại đúng mã lỗi này) | đã sửa (26 test của `test_clause_assembly_blocks` + `test_coverage_uncertain_scope` đạt) |
| `CoverageInvalid("uncertain_page_mismatch")` khi uncertainty chỉ ở preamble | tái hiện (`uncertain_spans=0`, `uncertain_pages=[1]`) | đã sửa |

## 3. Kết quả chạy thật trên `51ea372`
- `ruff check app scripts check_supabase_connection.py diagnose_supabase_storage.py`: sạch. `pip check`: sạch.
- `pytest -q` toàn bộ backend (Windows, `PSModulePath` của Windows PowerShell): **3764 passed, 20 skipped, 3 failed** trong 24 phút 58 giây. Ba lỗi là baseline đã biết `test_legal_reasoning_risk_heldout.py::test_heldout_unfaithful_proposals_are_rejected` (3 ca).
- Docker (`backend/Dockerfile`, 512 MiB, 0,1 CPU, bộ biến production đầy đủ với khóa giả, Supabase giả): `/health` 200 sau 143 s (lần đo cùng lúc với bộ test nên có thể chậm hơn bình thường); worker qua cấu hình, workspace recovery và khởi tạo SDK rồi chỉ dừng ở `ConnectError` (Supabase giả); không OOM, 0 restart; 0 chuỗi khóa trong log; RSS container khi rảnh ≈ 116 MiB.

## 4. Phát hiện mới từ đọc mã và tái hiện (đưa vào các task kế tiếp)
1. **(W1-T2, đã tái hiện)** Điều khoản có từ **51 block** trở lên làm `build_coverage_draft` ném `pydantic.ValidationError` không phân loại, vì `CoverageDraftEntry.segments` tối đa `MAX_SEGMENTS = 50`. 49 và 50 block vẫn đạt. Trước PR #11 cùng tài liệu bị chặn sớm bằng `ContractClauseLimitExceeded` có kiểu, nên PR #11 làm lộ một đường lỗi mới ở ngưỡng này.
2. **(W1-T1, từ đọc mã)** Với review, `contract_files.py` chỉ chặn PDF ở 500 trang và 20 MiB (ảnh 20 Mpx); `DigitalPdfExtractor.render_pages` rasterize 2× **không có ngân sách trang hay kích thước** ⇒ chi phí (mỗi trang một lần OCR Gemini) và RAM chưa bị chặn trong phạm vi 500 trang hoặc MediaBox rất lớn. Chưa đo, chưa chứng minh bằng thử nghiệm.

## 5. Chưa giải quyết
- SHA Render thật và log staging (cần chủ dự án).
- Hành vi AI end-to-end sau PR #11/#12 trên staging (cần một review có duyệt chi phí).
- RAM đỉnh khi chạy một review hoàn chỉnh trên 512 MiB.
