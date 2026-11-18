# High-priority functional gaps — Roadmap

> **Quyết định thực thi của owner (2026-11-18, lượt triển khai):** mọi batch triển khai **tuần tự trên một nhánh duy nhất** `feat/high-priority-functional-gaps` trong một worktree; các tên nhánh riêng trong từng plan được thay bằng nhánh này. Owner cho phép viết và kiểm thử local migration 0020 (design GAP-04 Q2 cho phần code) và đổi điều hướng admin-only (Q5). **Không** cho phép: áp dụng 0020 lên Cloud, deploy, merge, push, đổi branch protection, duyệt nội dung chính sách. Mỗi task một commit sau khi review.
> GAP-05 đã bị owner loại khỏi phạm vi (2026-11-18).
> Ngoài phạm vi theo owner: đánh giá cách Gemini xử lý dữ liệu, tier API, billing.
> Xác minh: `docs/superpowers/specs/2026-11-18-high-priority-gaps-audit.md`. Phương pháp thực thi: `superpowers:subagent-driven-development`.

## 1. Batch, thứ tự, sẵn sàng

| # | Batch | Plan | Trạng thái | Điều kiện còn thiếu |
|---|---|---|---|---|
| B0 | GAP-06 Frontend CI | `2026-11-18-frontend-ci.md` | **READY** | Owner cho phép push nhánh để chạy kiểm chứng trên GitHub (Task 3); branch protection là hành động của owner sau merge |
| B1 | GAP-01 Xóa hợp đồng | `2026-11-18-contract-deletion.md` | **READY** | Owner duyệt câu chữ ở review PR (không chặn việc code); kiểm thử thật cần cho phép riêng |
| B2 | GAP-03 Hiện/Ẩn tin | `2026-11-18-listing-visibility.md` | **READY** | Owner duyệt câu chữ bảng A1.1 ở review PR |
| B3a | GAP-04 backend (0020 + endpoint ảnh) | `2026-11-18-admin-moderation.md` Task 0a–2 | **BLOCKED** | Owner duyệt rõ ràng design §B3 (Q2). Áp dụng Cloud cần lần duyệt thứ hai (Task 6) |
| B3b | GAP-04 frontend | cùng file, Task 0b–5 | **BLOCKED** | Q5 (đổi hành vi điều hướng admin-only); merge sau B3a |
| B4 | GAP-02 cổng build | `2026-11-18-privacy-notice-gate.md` Task 0–3 | **READY** (code + review, giữ Draft) | **Không được merge trước B4'** (design GAP-02 §10); giả định biến hệ thống Vercel phải được xác minh ở Task 3 |
| B4' | GAP-02 nội dung đã duyệt | cùng file, Task 4–5 | **BLOCKED** | Văn bản thông báo đã duyệt + URL chính sách thật (Q1, Q2); B1 trên production nếu đoạn 3 nói về xóa |

Không batch nào ở trạng thái NEEDS_REVISION sau rà soát lần 2.

## 2. Phụ thuộc đã kiểm (theo file thực tế mỗi batch sửa)

| Batch | File sửa/tạo | Phụ thuộc cứng (code/merge) | Phụ thuộc mềm (kiểm thử thật) |
|---|---|---|---|
| B0 | `frontend/package.json`, `.github/workflows/frontend-ci.yml` | — | — |
| B1 | `frontend/src/lib/api/historyApi.ts`, `frontend/src/features/contracts/{deletion.ts,useContractHistory.ts,SavedContractsScreen.tsx,LiveContractsScreen.tsx}`, tests, `frontend/tests/browser/contract-deletion.check.js`, `docs/backend/MVP_RECOVERY_RUNBOOK.md` | B0 merged (script `npm test`, CI trên PR) | — |
| B2 | `frontend/src/lib/api/landlordApi.ts` (thêm show/hide), `frontend/src/features/landlord/{listingStatus.ts,useListingEditor.ts,CreateListingScreen.tsx}`, tests, `landlord-live.check.js` | B0 merged | Cần admin duyệt tin (B3 hoặc curl) để thấy tin công khai |
| B3a | `backend/migrations/0020_*`, `backend/migrations/tests/0020_*`, `backend/app/services/listing_media.py`, `backend/app/api/v1/endpoints/listing_media.py`, backend tests, `docs/api/API_CONTRACT.md` | Owner Q2 | — (backend CI đã chạy cho PR vào `dev`) |
| B3b | `frontend/src/lib/api/adminApi.ts`, `frontend/src/lib/api/landlordApi.ts` (**chỉ export** `parseManagedVersion`), `frontend/src/app/{navigation.ts,App.tsx}`, `frontend/src/features/admin/*`, `frontend/src/features/account/AccountScreen.tsx`, tests | B0, B3a merged, Q5 | B2 (tin duyệt xong chỉ công khai khi chủ trọ bật) |
| B4 | `frontend/src/features/contract-review/pages/releaseGate.ts`, `frontend/vite.config.ts`, `frontend/.env.example`, `docs/backend/CLOUD_5_4_STAGING_DEPLOY_GUIDE.md`, tests | B0 merged; **merge sau B4'** | Vercel Preview log |
| B4' | `frontend/src/features/contract-review/pages/dataNotice.ts`, `frontend/tests/lib/data-notice.test.ts`, 2 browser check | Owner Q1/Q2; B1 trên production nếu nhắc tới xóa | — |

Thay đổi so với lần 1: **B2 → B3b không còn là phụ thuộc cứng** (hai batch không chung file; B3b không dùng `listingStatus.ts`). Điểm chạm duy nhất là `landlordApi.ts`: B2 thêm method, B3b chỉ thêm `export` cho parser — xung đột merge nhỏ, xử lý bằng rebase B3b lên `dev` sau khi B2 merge.

```mermaid
flowchart LR
    B0 --> B1
    B0 --> B2
    B0 --> B3b
    B0 --> B4
    Q2[(Owner Q2)] --> B3a --> B3b
    Q5[(Owner Q5)] --> B3b
    Q12[(Owner Q1/Q2 GAP-02)] --> B4p[B4']
    B1 -. production .-> B4p
    B4p --> B4m[merge B4]
    B4 --> B4m
    B2 -. kiểm thử thật .-> B3b
```

## 3. Song song hóa
- **Đợt 1:** B0 một mình (nhanh; mở khóa CI cho mọi PR frontend).
- **Đợt 2 (song song, worktree riêng, nhánh riêng từ `dev`):** B1 ∥ B2 ∥ B4 (Draft); B3a chạy song song ngay khi Q2 được duyệt (backend, không phụ thuộc B0).
- **Đợt 3:** B3b sau khi B3a merge (rebase sau B2 nếu B2 đã merge).
- **Đợt 4:** B4' khi có nội dung; sau đó merge B4.
- Quy tắc cho subagent song song: brief ghi đúng danh sách file của batch (bảng §2); cấm sửa file ngoài danh sách; mỗi worktree `npm ci` riêng (không dùng junction `node_modules` chung khi chạy song song); mỗi agent dùng cổng dev server riêng (`globalThis.LIVE_URL`) và phiên `playwright-cli -s=<batch>` riêng, đóng khi xong; không agent nào push/commit lên `dev`.

## 4. Quy trình review (mọi batch)
1. Mỗi plan bắt đầu bằng **Task 0 baseline** sau `npm ci` (frontend) hoặc bộ kiểm AGENTS.md (backend); baseline đỏ ⇒ dừng.
2. Sau mỗi task: reviewer subagent mới, đối chiếu diff với task + design; ghi kết luận vào checklist.
3. **Review bảo mật độc lập** (subagent riêng) bắt buộc cho: B3a (migration + endpoint), B3b (guard/điều hướng), B4 (mọi đường cổng có thể tắt trên production). B1 nằm trong review cuối nhánh với trọng tâm bảo mật (token, owner, dữ liệu nhạy cảm trong lỗi).
4. Cuối batch: whole-branch review (`superpowers:requesting-code-review`), rồi PR Draft khi owner yêu cầu.

## 5. Tích hợp, hồi quy, rollback
- Sau mỗi merge vào `dev`: CI B0 chạy trên `push`; chạy tay `tenant-live`, `landlord-live`, `contract-review-flow`, `route-guard` (Chromium + WebKit). `saferoom.check.js` chập chờn trên WebKit khi dev server lạnh — chạy lại một lần trước khi kết luận.
- Merge vào `dev` có thể = deploy production (Vercel, chưa xác minh) → merge từng PR, kiểm production sau mỗi merge, owner quyết định thời điểm.
- Rollback: B0/B1/B2/B3b = revert PR. B3a = revert PR; function 0020 nếu đã áp dụng thì để lại (chỉ service_role) hoặc gỡ bằng `0021`, không sửa file đã áp dụng. B4 = revert PR (không có biến bỏ qua). B4' = giữ nội dung đã duyệt, hoặc revert cùng B4.

## 6. Cổng chất lượng xuyên suốt
| Cổng | Áp dụng | Bằng chứng tối thiểu |
|---|---|---|
| Ownership/authorization | B1, B2, B3a, B3b | Test backend hiện có (B1, B2); test 403/404 + smoke (B3a); guard test + 0 request admin cho non-admin (B3b) |
| Cross-user / cross-version | B1, B3a | Mock + SQL smoke; **kiểm thử hai tài khoản trên Cloud vẫn UNVERIFIED** tới khi owner cho phép |
| Vòng đời file nhạy cảm | B1 | Worker hiện có + runbook giám sát; xóa object thật cần truy vấn read-only được duyệt |
| Chi phí AI | Không batch nào gọi AI | B1 kiểm thử thật không cần tạo review mới |
| Mobile/accessibility | B1, B2, B3b | 375 px không tràn, bàn phím, `role=status/alert`; thiết bị thật vẫn UNVERIFIED (G-MOBILE) |
| Hợp đồng API / DB | B3a | `API_CONTRACT.md` cùng PR; migration mới, owner duyệt 2 lần (code, Cloud) |
| Phát hành | B4/B4' | Thứ tự merge §10 GAP-02; log `notice-gate` làm bằng chứng |
| CI/deploy | Tất cả | CI xanh là điều kiện cần, **không** chứng minh sẵn sàng production |

## 7. Lịch sử sửa đổi
**Lần 2 (2026-11-18, theo review owner):**
- GAP-06: thêm baseline hợp lệ sau `npm ci` (design §5, plan Task 0); tiêu chí kiểm chứng CI bằng run thật và tiêu chí branch protection (design §6).
- GAP-01: tách rõ 202 ≠ xóa vật lý (design §2); giám sát `deletion_failed` bằng log + 3 truy vấn chỉ-đọc trong runbook (design §9, plan Task 5); sửa lỗi phân trang sau xóa (`loaded -= 1`, `mergePage` chống trùng/hồi sinh); ghi nhận DELETE lặp sau hoàn tất trả 202; upload dở ngoài phạm vi UI; bỏ chữ "vĩnh viễn" trong câu xác nhận.
- GAP-03: bảng trạng thái A1.1 (7 hàng) cho trước/sau duyệt và bản cũ còn công khai khi có bản mới chờ duyệt.
- GAP-04: điều hướng cho tài khoản chỉ có `admin` (bảng §B4, đổi test `navigation.test.ts:44` có chủ đích); màn admin có Đăng xuất; SQL 0020 siết: `m.listing_id = v.listing_id`, loại `draft`, admin check trước mọi đọc, không SQL động; smoke kiểm EXECUTE của `anon`/`authenticated`; review bảo mật độc lập; hai lần duyệt (code, Cloud).
- GAP-02: cổng tự bật theo `VERCEL`/`VERCEL_ENV`, thiếu/lạ cấu hình = bật; không có biến bỏ qua; quy tắc merge B4' trước B4; xác minh giả định Vercel bằng log Preview; loại Gemini/tier/billing khỏi phạm vi.
- Roadmap: B2 → B3b hạ xuống phụ thuộc mềm; thêm nhãn READY/BLOCKED; quy trình review và song song hóa.
