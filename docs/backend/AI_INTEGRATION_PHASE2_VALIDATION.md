# AI × Backend — Phase II: line endings fix & merge validation (2026-11-04)

> **Cập nhật (cùng merge):** quyết định owner — hai migration AI đã được đổi tên thành `0015_legal_rag_storage.sql` / `0016_legal_rag_lexical_search.sql` (SQL không đổi byte; `0017` dành cho Phase III). Các đoạn dưới đây nói về "trùng số 0004/0005 chưa giải" là trạng thái trước khi đổi tên. DB EXECUTION HISTORY UNVERIFIED.

Merge vẫn chưa commit: HEAD `c09a8d9`, `MERGE_HEAD` `522f913`, 0 xung đột. Không push, không đổi tên migration, không apply SQL, không gọi Gemini/Supabase.

## .gitattributes (thêm, đã stage)
```
backend/app/tests/ai/test_legal_reasoning_risk_heldout.py text eol=lf
backend/migrations/**/*.sql text eol=lf
backend/app/tests/ai/fixtures/risk_heldout_v2/cases.jsonl text eol=lf
data/legal-corpus/**/*.md text eol=lf
```
41 tệp tracked khớp (40 SQL + 1 test); index vốn đã LF, working copy của đúng 41 tệp này được chuyển CRLF→LF (hash qua bộ lọc = hash index; không đổi nội dung). Hai mẫu còn lại hiện không khớp tệp tracked nào (JSONL chưa tracked; corpus nằm ngoài repo). Không renormalize, không sửa test/hash.

## Kiểm thử (offline, Python 3.12.10, PYTHON_DOTENV_DISABLED=1)
| Kiểm tra | Kết quả |
|---|---|
| `test_legacy_evidence_integrity` | **1 passed** (trước: failed) |
| compile / Ruff / `pip check` / `git diff --cached --check` | sạch |
| Bộ AI (`app/tests/ai`) | 3 failed, 1452 passed, 20 skipped — 3 lỗi là legacy `test_legal_reasoning_risk_heldout` (đã biết) |
| Toàn bộ | **144 failed, 2491 passed, 20 skipped** (trước: 145 / 2490) |
| Baseline backend `c09a8d9` riêng | 144 failed, 1023 passed |

Phân loại 144: 141 lỗi môi trường backend có sẵn (cùng test id ở baseline; Windows ACL/workspace…) + 3 legacy AI. **Không có lỗi mới.** 3 test schema/OpenAPI lỗi ở baseline nay qua (nguyên nhân chưa truy).

## An toàn merge
- 17/17 tệp AI core bảo vệ IDENTICAL với `522f913`; 198/204 tệp AI giống hệt, 6 khác: 5 tệp dùng chung đã giải + `scripts/phase3_live.py` (chỉ bỏ dòng trống cuối file).
- Backend: 203/208 giống hệt; tệp bảo mật/worker/API/adapter/provenance/policy không đổi (chỉ `repositories/legal_vectors.py` thêm mới của AI).
- Quét secrets trên dòng thêm: 0; route mới: 0; `.env`/sqlite/.venv/.claude: 0; không bật flag; không runner migration.
- `git status` hiện 41 dòng ` M` nhưng `git diff` rỗng và hash qua bộ lọc bằng hash index: chỉ là stat-cache của index cũ trong lúc merge, không phải thay đổi nội dung.

## Còn lại
- Migration: M1/M2/M3 chờ DB owner cấp số; 0004/0005 AI vẫn trùng số backend (UNRESOLVED trong README).
- Merge commit chưa đủ điều kiện (mục 6 của `AI_INTEGRATION_MIGRATION_RECONCILIATION.md`, điều kiện 2 chưa đạt).
