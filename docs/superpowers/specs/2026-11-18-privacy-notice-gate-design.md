# GAP-02 — Thông báo xử lý dữ liệu thật và cổng phát hành G-PRIV (design)

> Trạng thái: **Đề xuất, chờ owner duyệt (rà soát lần 2, 2026-11-18). G-PRIV vẫn BLOCKED.** Tài liệu này không phải văn bản pháp lý đã duyệt.
> Bằng chứng: [audit §1.2](2026-11-18-high-priority-gaps-audit.md#12-gap-02--luồng-dữ-liệu-đã-xác-minh).
> **Ngoài phạm vi theo owner:** đánh giá cách Gemini xử lý dữ liệu, tier API, billing.

## 1. Vấn đề và tác động
Người dùng production tải hợp đồng thật lên sau khi đọc một thông báo `demo` 3 câu, không có liên kết chính sách. Không có cơ chế nào ngăn một bản build production phát hành khi thông báo chưa được duyệt; nhánh cổng phát hành cũ đã mất.

## 2. Yêu cầu
- R1. Nội dung tiếng Việt, ngắn, đọc được trên điện thoại, mô tả **đúng** những gì hệ thống làm (§5).
- R2. Liên kết tới chính sách đầy đủ ở URL HTTPS công khai thật do owner cung cấp.
- R3. Tích xác nhận trước **mỗi** lần tải lên (hành vi hiện có, `startGate.ts:26`, giữ nguyên).
- R4. **Fail-closed, không phụ thuộc người nhớ đặt biến**: build production trên Vercel tự bật cổng; thiếu cấu hình môi trường thì coi như production (chặn), không coi như dev (cho qua).
- R5. Dev local, CI và Vercel Preview vẫn build/deploy được với thông báo `demo`.
- R6. Không hứa hẹn về thời hạn xóa, bảo mật, tuân thủ pháp luật hay cam kết của nhà cung cấp khi chưa xác minh.
- R7. Mỗi build ghi một dòng quyết định của cổng (môi trường, bật/tắt, đạt/không) — không in nội dung thông báo — để có bằng chứng từ build log.

## 3. Phạm vi
- **MVP**: cổng build tự kích hoạt theo môi trường; test; bản nháp nội dung để owner/pháp lý duyệt.
- **Non-goals**: tự viết chính sách; lưu xác nhận phía server (§9 Q3); đổi luồng upload; đổi nhà cung cấp AI; đánh giá điều khoản/tier/billing Gemini (owner loại trừ); biến "bỏ qua cổng" (§8).

## 4. Thành phần tái sử dụng
`DATA_NOTICE`, `isNoticeReleasable`, `NoticeStatus` (`frontend/src/features/contract-review/pages/dataNotice.ts`); `DataNotice.tsx` (đã hiện liên kết khi có `policyUrl`); `tests/lib/data-notice.test.ts` (test `RELEASE_GATE=1`, giữ nguyên); `vite.config.ts` (chỉ có plugin React).

## 5. Sự thật mà nội dung phải phản ánh
| Sự thật | Nguồn |
|---|---|
| Tệp gốc lưu trong kho riêng tư (Supabase Storage) | audit §1.2 |
| Ảnh từng trang và văn bản điều khoản được gửi tới dịch vụ AI của Google (Gemini) để nhận dạng chữ và phân tích | `gemini_ocr.py:229-237`, `gemini_legal_queries.py`, `gemini_legal_reasoning.py` |
| Văn bản trích xuất và báo cáo được lưu để xem lại | `0005…:425`, `:327` |
| Dữ liệu được giữ tới khi người dùng xóa; không có tự xóa theo lịch | không có job TTL |
| Người dùng xóa được trong mục Lịch sử; xóa là **yêu cầu**, dữ liệu được xóa sau đó | **chỉ đúng sau khi B1 (GAP-01) lên production**; ngữ nghĩa 202 ≠ completed (design GAP-01 §2) |
| Kết quả là thông tin tham khảo, không phải ý kiến pháp lý | D-07 |

## 6. Bản nháp nội dung (DRAFT — chưa duyệt, không dùng cho production)
1. *Khi bạn tải hợp đồng lên, SAFENEST AI lưu tệp trong kho lưu trữ riêng tư của hệ thống để phân tích và để bạn xem lại.*
2. *Hình ảnh các trang và nội dung chữ của hợp đồng được gửi tới dịch vụ AI của Google (Gemini) để nhận dạng chữ và phân tích điều khoản.*
3. *Văn bản trích xuất và báo cáo được lưu cho tới khi bạn yêu cầu xóa hợp đồng trong mục Lịch sử.*
4. *Báo cáo chỉ mang tính tham khảo, không phải ý kiến tư vấn pháp lý.*
5. *Hạn chế tải lên giấy tờ có thông tin không cần thiết (ví dụ ảnh CCCD).*
Liên kết: *Xem chính sách xử lý dữ liệu* → `{POLICY_URL do owner cung cấp}`.
Câu 3 chỉ dùng khi B1 đã lên production. Câu 2 mô tả luồng kỹ thuật đã xác minh; nội dung pháp lý về nhà cung cấp do owner/pháp lý quyết định ngoài tài liệu này.

## 7. Kiến trúc cổng phát hành

Quyết định môi trường (thuần, test được) — **thứ tự đánh giá**:

| # | Điều kiện | Kết quả |
|---|---|---|
| 1 | `SAFENEST_REQUIRE_APPROVED_NOTICE === 'true'` | cổng **bật** (ép bật ở mọi nơi, dùng để thử) |
| 2 | `VERCEL` khác rỗng và `VERCEL_ENV === 'preview'` hoặc `'development'` | cổng tắt |
| 3 | `VERCEL` khác rỗng và `VERCEL_ENV` khác (gồm `'production'`, rỗng, không đặt, giá trị lạ) | cổng **bật** (fail-closed khi thiếu cấu hình) |
| 4 | Không phải Vercel (`VERCEL` không đặt hoặc rỗng) | cổng tắt (local, CI) |

Rà soát bảo mật B4 (2026-11-18): bản đầu chỉ coi `VERCEL === '1'` là Vercel, nên một giá trị khác (ví dụ `'true'`) sẽ tắt cổng; đã đổi sang "khác rỗng" để fail-closed. Khuyến nghị thêm của review: khi merge B4' + B4, owner **đặt luôn** `SAFENEST_REQUIRE_APPROVED_NOTICE=true` cho Production (cờ chỉ siết, không nới) thay vì chỉ đặt khi log Preview cho thấy biến hệ thống vắng mặt. Ngoài phạm vi: người có quyền sửa env project Vercel hoặc sửa `vercel.json`/`vite.config.ts` (đó là quyền quản trị/ghi repo, được bảo vệ bởi review + branch protection).

Cổng bật mà `isNoticeReleasable(DATA_NOTICE)` sai → `this.error(...)` trong plugin Vite ở `buildStart` (`apply: 'build'`) → Vercel không có artefact, giữ bản production trước.

```mermaid
flowchart TD
    A[vite build] --> F{SAFENEST_REQUIRE_APPROVED_NOTICE == 'true'}
    F -- có --> G[gate ON]
    F -- không --> V{VERCEL == '1'}
    V -- không --> OFF[gate OFF: local/CI]
    V -- có --> E{VERCEL_ENV in preview, development}
    E -- có --> OFF
    E -- không / thiếu / lạ --> G
    G --> R{isNoticeReleasable}
    R -- true --> OK[build tiếp]
    R -- false --> X[build FAIL + lý do]
    OFF --> OK
```

Căn cứ giả định (**UNVERIFIED, phải kiểm bằng build log**): Vercel đặt biến hệ thống `VERCEL=1` và `VERCEL_ENV` (`production|preview|development`) trong bước build. Plan Task 3 xác minh bằng dòng log R7 trên một deployment Preview trước khi B4 được merge.

Rủi ro còn lại: (a) nếu Vercel không đưa biến hệ thống vào bước build (ví dụ tùy chọn "Automatically expose System Environment Variables" bị tắt), cả `VERCEL` lẫn `VERCEL_ENV` vắng mặt → nhánh #4 tắt cổng. Phát hiện bằng Task 3 của plan: Preview phải log `off (vercel preview)`; nếu log `off (not vercel)` thì dừng và owner phải đặt thêm `SAFENEST_REQUIRE_APPROVED_NOTICE=true` cho Production. (b) Nếu frontend chuyển khỏi Vercel, nhánh #4 tắt cổng. Giảm thiểu: comment trong `vite.config.ts` và tài liệu deploy ghi rõ; nền tảng mới phải đặt `SAFENEST_REQUIRE_APPROVED_NOTICE=true` cho production.

## 8. Phương án và quyết định
| Phương án | Ưu | Nhược | Quyết định |
|---|---|---|---|
| A1. Cờ thủ công `SAFENEST_REQUIRE_APPROVED_NOTICE` (bản 1) | Đơn giản | **Quên đặt = bypass im lặng** (vi phạm R4) | Thay bằng A2 |
| **A2. Tự bật theo `VERCEL`/`VERCEL_ENV`, thiếu cấu hình = bật** (trên) | Fail-closed mặc định; preview/dev/CI không bị ảnh hưởng | Dựa vào biến hệ thống Vercel (cần xác minh); merge sớm sẽ chặn deploy production | **Đề xuất** |
| A3. Bật theo `mode === 'production'` của Vite | Không phụ thuộc Vercel | Chặn cả `npm run build` local và CI | Loại |
| A4. Thêm biến "cho phép bỏ qua" | Deploy được khi chưa có nội dung | Chính là đường bypass; dễ để quên bật | **Loại**: thay bằng quy tắc thứ tự merge (§10) |
| B. Cổng runtime (vô hiệu upload) | Không chặn deploy | Tắt tính năng chính trong bundle | Không |

**Quyết định khi triển khai (2026-11-18):** cờ ép bật được đặt tên `SAFENEST_REQUIRE_APPROVED_NOTICE` (bản thiết kế trước ghi `VITE_REQUIRE_APPROVED_NOTICE`). Lý do: test bảo mật hiện có `frontend/tests/lib/security.test.ts` chỉ cho phép các biến `VITE_*` công khai đã khai báo xuất hiện trong `src/`; cờ này chỉ đọc lúc build qua `process.env` trong `vite.config.ts`, không phải biến phía client, nên không mang tiền tố `VITE_` (tránh bị hiểu nhầm hoặc vô tình lộ vào bundle) và không nới allow-list của test bảo mật.

## 9. Câu hỏi mở / cổng duyệt (owner)
- Q1 **(blocker B4')**: Văn bản thông báo đã duyệt (paragraphs + nhãn xác nhận).
- Q2 **(blocker B4')**: URL chính sách thật (HTTPS, domain do nhóm kiểm soát) và ai duyệt nội dung chính sách.
- Q3: Có cần lưu bằng chứng xác nhận phía server? Nếu có ⇒ design riêng (migration + API). Đề xuất: chưa cho MVP trừ khi pháp lý yêu cầu.
- Q4: Chấp nhận thứ tự merge §10 (cổng chỉ merge sau khi nội dung đã duyệt nằm trên `dev`).

## 10. Thứ tự merge (bắt buộc để không làm gãy production)
Vì A2 bật cổng ngay trên Vercel Production, **B4 không được merge trước B4'**. Có thể code và review B4 sớm (giữ Draft), nhưng:
1. B4' (nội dung `approved` + URL) merge trước, hoặc
2. B4' và B4 merge trong cùng một PR,
rồi một deployment Production phải build xanh. Trước thời điểm đó G-PRIV vẫn BLOCKED và trạng thái production không đổi so với hôm nay.

## 11. Tiêu chí chấp nhận
1. Bảng §7: mỗi tổ hợp biến (gồm `VERCEL=1` + `VERCEL_ENV` không đặt / rỗng / `Production` viết hoa / `staging`) cho đúng bật/tắt — test đơn vị.
2. Local `npm run build` (không biến) với notice `demo`: thành công; log `notice-gate: off (not vercel)`.
3. `SAFENEST_REQUIRE_APPROVED_NOTICE=true` + `demo`: build thất bại, thông điệp nêu `status=demo` và `policyUrl=missing`, không in paragraph.
4. Mô phỏng `VERCEL=1` không có `VERCEL_ENV` + `demo`: build thất bại.
5. Approved + URL HTTPS công khai: build thành công ở mọi tổ hợp.
6. Vercel Preview thật: build log có `notice-gate: off (vercel preview)` (bằng chứng cho giả định §7).
7. `RELEASE_GATE=1` test hiện có vẫn đỏ khi notice là `demo`.
8. G-PRIV chỉ PASSED khi: Q1, Q2 trả lời và ghi lại; B4' và B4 đã merge theo §10; một deployment Production build xanh với log `notice-gate: on (vercel production) pass`.
