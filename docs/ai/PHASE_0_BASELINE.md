# PHASE 0 — Baseline & Environment Stabilization

**Ngày thực hiện:** 2026-11-02

**Workspace:** `E:\project\safenest-ai-limitations`

**Branch:** `feature/ai-reasoning-improvements`

**Phạm vi:** Backend offline checks; không kiểm tra frontend, HTTP API/worker end-to-end; không gọi Gemini, Embedding hoặc Supabase thật.

## 1. Git và phạm vi thay đổi

Trạng thái trước khi thực hiện Phase 0 đã có các thay đổi local từ công việc generalization:

- `backend/app/integrations/ai/gemini_legal_reasoning.py` — đã sửa trước Phase 0.
- `backend/app/services/legal_reasoning_mvp.py` — đã sửa trước Phase 0.
- `backend/app/tests/ai/test_gemini_legal_reasoning_mvp.py` — đã sửa trước Phase 0.
- `docs/ai/LEGAL_REASONING_GENERALIZATION_REPORT.md` — file local chưa tracked, có trước Phase 0.
- `docs/ai/SAFENEST_HYBRID_LITE_PHASED_IMPLEMENTATION_PLAN.md` — file local chưa tracked, có trước Phase 0.

Thay đổi thuộc Phase 0:

- `backend/requirements.txt`: thêm dependency runtime được pin:
  `tzdata==2026.6`.

Không sửa production business logic, reasoning validator, frontend, HTTP API, worker, authentication hoặc database.

## 2. Môi trường đã kiểm tra

- Python: `3.12.10` (64-bit, Windows).
- Interpreter: `backend/.venv/Scripts/python.exe`.
- Pytest chạy với `PYTHON_DOTENV_DISABLED=1` để không nạp `.env` thật.
- Dependency sau điều chỉnh: `tzdata==2026.6`.

## 3. Điều tra sáu lỗi timezone

### Bằng chứng trước khi sửa

Lệnh kiểm tra `ZoneInfo("Asia/Ho_Chi_Minh")` trong backend virtualenv thất bại với:

```text
zoneinfo._common.ZoneInfoNotFoundError: 'No time zone found with key Asia/Ho_Chi_Minh'
ModuleNotFoundError: No module named 'tzdata'
```

`zoneinfo.TZPATH` trong Python Windows virtualenv là rỗng và virtualenv không có thư mục/package `tzdata`. `pip show tzdata` cũng xác nhận package chưa được cài.

Nguyên nhân là lỗi môi trường/dependency, không phải lỗi production reasoning hoặc embedding implementation. Test smoke tạo timestamp Asia/Ho_Chi_Minh trước khi thực hiện mock embedding flow, nên thiếu timezone data làm các test kết thúc trước phần kiểm tra hành vi chính.

### Điều chỉnh

Đã cài `tzdata` vào đúng `backend/.venv` và thêm dependency pin vào `backend/requirements.txt` để môi trường tái tạo được:

```text
tzdata==2026.6
```

Sau điều chỉnh, kiểm tra thành công:

```text
Asia/Ho_Chi_Minh
2026.6
```

Không skip, xfail hoặc thay đổi test để che lỗi.

## 4. Kết quả kiểm tra

Các lệnh được chạy từ thư mục `backend` với `PYTHON_DOTENV_DISABLED=1`.

| Kiểm tra | Kết quả | Bằng chứng |
|---|---:|---|
| Embedding smoke tests | **PASS** | `7 passed` |
| Targeted AI tests: `app/tests/ai` | **PASS** | `452 passed, 19 skipped` |
| Full backend pytest suite | **PASS** | `716 passed, 19 skipped` trong 41.35 giây |
| Ruff | **PASS** | `All checks passed!` |
| `pip check` | **PASS** | `No broken requirements found.` |
| `git diff --check` | **PASS** | Không có whitespace error |

Các embedding smoke tests chỉ dùng fake client trong test; không phát sinh request thật tới Gemini.

## 5. Phân loại skipped tests và warnings

### Skipped

Có `19 skipped` trong targeted/full suite. Đây là các test phụ thuộc private fixture hoặc live artifact không có trong workspace, phù hợp với giới hạn offline hiện tại. Chưa coi các test này là bằng chứng provider/live integration hoạt động.

Không có test failure sau khi bổ sung timezone data.

### Warnings không blocking

Pytest ghi nhận:

1. `pytest-asyncio`: chưa đặt `asyncio_default_fixture_loop_scope`; đây là deprecation warning, không làm test fail.
2. Starlette/FastAPI TestClient: cảnh báo tương thích `httpx` và `httpx2`.
3. Pytest cache không ghi được `.pytest_cache` do Windows permission (`Access denied`); không ảnh hưởng việc thực thi hoặc kết quả test.

Các warning này không được sửa trong Phase 0 vì không phải blocker baseline và việc sửa dependency/API warning có thể mở rộng phạm vi ngoài nhiệm vụ.

## 6. Những lần chạy không hợp lệ

Một số lệnh đầu tiên được khởi chạy từ repository root nhưng dùng đường dẫn tương đối của thư mục `backend`, dẫn tới pytest báo `file or directory not found` với exit code 4/127. Các lần đó được phân loại là lỗi invocation/workdir, **không phải test result**. Sau đó toàn bộ lệnh được chạy lại bằng dạng `cd backend && ...` và kết quả ở mục 4 là kết quả chính thức.

## 7. Blockers và giới hạn còn lại

### Phase 0 blockers

**Không còn test failure chưa giải thích trong môi trường backend đã cấu hình.** Gate Phase 0 đạt cho các kiểm tra offline được thực hiện.

### Giới hạn chưa kiểm chứng

- Chưa kiểm tra Gemini/Embedding API thật.
- Chưa kiểm tra Supabase thật, grants/RLS hoặc vector retrieval cloud.
- Chưa kiểm tra frontend, HTTP API/worker và end-to-end integration; các thành phần này đang phát triển theo xác nhận của nhóm.
- 19 test skip vẫn cần private fixture hoặc live artifact để kiểm chứng riêng.
- Các warning về pytest-asyncio, Starlette/httpx và quyền ghi pytest cache vẫn tồn tại.
- Kết quả này chỉ xác nhận baseline test và môi trường; không chứng minh semantic/legal correctness trên hợp đồng thật.

## 8. Quyết định chuyển phase

Phase 0 đã hoàn thành theo phạm vi offline và không còn blocker test chưa giải thích. Phase tiếp theo chỉ nên bắt đầu sau khi người phụ trách review báo cáo này. Không thực hiện Phase 1 trong lượt này.
