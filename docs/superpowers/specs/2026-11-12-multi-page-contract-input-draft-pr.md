# Nội dung Draft PR: nhập hợp đồng nhiều trang ảnh → một PDF

> Bản nháp mô tả PR (theo `.github/pull_request_template.md`). **Chưa tạo PR trên remote, chưa push.** Nhánh nguồn `feat/mobile-multi-page-contract-input` → đích **`dev`**, ở trạng thái **Draft** (D-7). Không merge khi G-PRIV và G-MOBILE còn BLOCKED.
> Phần dưới đường kẻ là nội dung dán vào PR.

---

## 📌 Tóm tắt thay đổi (Summary)

Cho phép người thuê gửi hợp đồng giấy nhiều trang để rà soát bằng AI: chọn nhiều ảnh JPG/PNG từ thư viện hoặc chụp từng trang bằng camera (tối đa **5 trang**), xem trước, đổi thứ tự, xóa, thêm, rồi **ghép thành một PDF ngay trên máy** và gửi qua `POST /api/v1/contracts` hiện có. Một hợp đồng, một review.

- **Chỉ frontend.** Không đổi backend, API, database, `reviewApi.ts`. `useLiveReview.ts` chỉ có thay đổi cộng thêm (cờ `uploadOutcomeUnknown`).
- Một trang ⇒ gửi **ảnh gốc** như luồng ảnh đơn hiện có (không ghép PDF). PDF đơn / ảnh đơn qua "Chọn tệp" giữ nguyên byte, tên, `Content-Type`.
- `pdf-lib@1.17.1` (ghim chính xác) chỉ được nạp động khi ghép PDF.
- Thông báo xử lý dữ liệu + ô xác nhận chưa tích là **nội dung thử nghiệm** ("[THỬ NGHIỆM, CHƯA ĐƯỢC DUYỆT]"); G-PRIV BLOCKED.

## 🏷️ Loại thay đổi (Type of Change)
- [x] ✨ Feature: Tính năng mới
- [x] 🐛 Bug fix: Sửa lỗi (các sửa sau review trong cùng nhánh)
- [ ] ♻️ Refactor: Tái cấu trúc mã nguồn (không đổi logic bên ngoài)
- [x] 📝 Docs: Cập nhật tài liệu
- [x] 🧪 Test: Bổ sung hoặc cập nhật bài kiểm thử
- [x] 🔧 Chore / Config: Thay đổi cấu hình, dependency hoặc CI/CD (thêm `pdf-lib@1.17.1`)

## 🔗 Liên kết Task / Issue
- Issue: # (chưa có số issue)
- Tài liệu liên quan:
  - [Thiết kế](2026-11-12-multi-page-contract-input-design.md), [kế hoạch](../plans/2026-11-12-multi-page-contract-input.md)
  - [Báo cáo Phase 0](2026-11-12-multi-page-contract-input-phase0-findings.md), [báo cáo xác minh Phase 2](2026-11-12-multi-page-contract-input-phase2-verification.md)
  - [Bảng đối chiếu spec/plan và giới hạn đã biết](2026-11-12-multi-page-contract-input-spec-reconciliation.md)
  - [QA di động (bộ QA + bản ghi)](2026-11-12-multi-page-contract-input-mobile-qa.md)
  - API không đổi: `docs/api/API_CONTRACT.md`

### Phạm vi file

| Nhóm | File |
|---|---|
| Luồng rà soát (sửa) | `frontend/src/features/contract-review/ContractReview.tsx`, `ContractReviewFlow.tsx`, `contract-review.css`, `useLiveReview.ts` (cộng thêm) |
| Module mới `pages/` | `limits`, `errors`, `resourceStats`, `types`, `pagesState`, `preparedCache`, `preparationGuard`, `capabilities`, `rasterizer`, `pdfLib`, `buildContractPdf`, `resolveUploadFile`, `dataNotice` + `DataNotice.tsx`, `pageMessages`, `thumbnailQueue`, `useContractPages`, `PageList.tsx`, `pages.css`, `startGate`, `uploadOutcome`, `releaseSources` |
| Dependency | `frontend/package.json`, `frontend/package-lock.json` (`pdf-lib@1.17.1`) |
| Unit test | `frontend/tests/lib/*.test.ts` (14 file mới) |
| Kiểm tra trình duyệt | `frontend/tests/browser/` mới: `multi-page-input`, `multi-page-lifecycle`, `multi-page-rasterizer`, `multi-page-pointer`, `legacy-upload`; sửa `contract-review-flow` |
| Tương thích backend | `frontend/tests/compat/emit-sample-pdfs.test.ts`, `backend_pdf_probe.py` (chỉ đọc, chạy validator thật của backend) |
| Fixtures tổng hợp | `frontend/tests/fixtures/make_page_fixtures.py`, `frontend/tests/fixtures/pages/*` (dữ liệu giả) |
| Bộ QA thiết bị (chỉ để thử) | `frontend/tests/qa/*` (mock backend chỉ nghe 127.0.0.1, Vite HTTPS riêng, trang chẩn đoán) |
| Tài liệu | `docs/superpowers/plans/…`, `docs/superpowers/specs/2026-11-12-multi-page-contract-input-*.md` |

**Không thay đổi:** `backend/**`, `docs/api/**`, migration/DB, `reviewApi.ts`, `vite.config.ts` production.

## 🧪 Cách kiểm thử thay đổi (How to Test)

Từ `frontend/`:
1. `node --test --experimental-strip-types "tests/**/*.test.ts"` (kỳ vọng 289 test: 287 pass, 0 fail, 2 skipped).
2. `RELEASE_GATE=1 node --test --experimental-strip-types tests/lib/data-notice.test.ts` (kỳ vọng **FAIL**: G-PRIV BLOCKED).
3. `npm run lint`, `npx tsc -b`, `npm run build`.
4. Kiểm tra trình duyệt: dev server với giá trị public giả (lệnh ở đầu mỗi file `tests/browser/*.check.js`), rồi `playwright-cli open --browser=chrome` (hoặc `webkit`) và `playwright-cli run-code --filename=tests/browser/<tên>.check.js`.
5. Tương thích backend: xem [báo cáo xác minh Phase 2](2026-11-12-multi-page-contract-input-phase2-verification.md) mục 4.
6. Thiết bị thật: [QA di động](2026-11-12-multi-page-contract-input-mobile-qa.md) (`node tests/qa/start-qa.mjs --ip <IPv4 Wi-Fi>`).

### Bằng chứng kiểm thử (lượt cuối, mã tại `3077bc6`; giả lập desktop, không phải thiết bị)

| Kiểm tra | Kết quả |
|---|---|
| Unit (`tests/**/*.test.ts`) | 289 / 287 pass / 0 fail / 2 skipped |
| `RELEASE_GATE=1` | chỉ test cổng phát hành thất bại (đúng thiết kế) |
| Mock QA self-check | 5/5 |
| Lint / tsc -b | 0 / 0 |
| Build | chunk đầu 662.24 kB (gzip 189.05 kB); `pdf-lib` 428.09 kB (gzip 178.30 kB), nạp động |
| Probe backend (PDF mẫu từ builder thật) | PASS 7/7; self-check 8/8 |
| multi-page-input / lifecycle / rasterizer / pointer | Chromium 158: 19/19, 30/30, 9/9, 8/8 — WebKit 27.2: 19/19, 30/30, 9/9, 8/8 |
| legacy-upload (so với base `f833501`) | 40/40 mỗi engine (baseline: 38 PASS + 2 N/A) |
| contract-review-flow | đạt mọi chiều rộng, rapid, zoom — Chromium và WebKit |

### Trạng thái từng nền tảng

| Nền tảng | Thiết bị / phiên bản | Trạng thái |
|---|---|---|
| Android Chrome (bắt buộc) | chưa cung cấp | **UNVERIFIED** |
| iOS Safari (bắt buộc) | iPhone 12 Pro Max, iOS 27, Safari: chỉ Phase 0, trang spike, một phần | **UNVERIFIED** cho giao diện đã giao |
| Samsung Internet (tùy chọn) | — | **UNVERIFIED** |
| iOS Chrome (tùy chọn) | — | **UNVERIFIED** |
| Desktop Chromium 158 / WebKit 27.2 (Playwright, Windows) | giả lập | Đạt (chỉ hồi quy desktop) |

Owner báo ngày 2026-11-14 rằng các bài thử di động "đã hoàn thành thành công", nhưng không có thông tin thiết bị, kết quả từng mục M1–M10, nhật ký upload hay tệp; nhật ký mock chỉ có một lần đăng nhập và không có upload. Vì vậy mọi mục thiết bị vẫn **UNVERIFIED** (chi tiết: QA di động, mục 13).

### Cổng phát hành

| Cổng | Trạng thái |
|---|---|
| G-PDF | Bằng chứng desktop/probe đủ; chờ owner ghi nhận |
| G-DEP | Ghim được duyệt; `npm audit` 10 moderate trước và sau ⇒ **chưa đạt audit = 0** |
| G-MOBILE | **BLOCKED** |
| G-PRIV | **BLOCKED** |
| G-REGRESSION | Đạt có điều kiện trên desktop; chờ owner xác nhận các khác biệt thấy được (bên dưới) |

### Ngoại lệ kích thước bundle (owner duyệt 2026-11-14)

Chunk đầu 662.24 kB (gzip 189.05 kB) so với base `f833501` 638.07 kB (gzip 180.30 kB): **+24.2 kB (+3.8%)**, vượt ngưỡng ±1% của kế hoạch. Owner duyệt ngoại lệ **chỉ cho tính năng này**; quy tắc chung không đổi; không dùng `React.lazy` ở MVP; `pdf-lib` vẫn nạp động. Hiệu năng trên điện thoại **chưa đo** (ước tính thêm ~9 kB gzip khi tải lần đầu).

### Quyền riêng tư

- Thông báo dữ liệu là **nội dung thử nghiệm**, không phải nội dung đã duyệt; không có URL chính sách. **G-PRIV BLOCKED.**
- **Không có cơ chế chặn lúc build:** bản build production vẫn hiện "[THỬ NGHIỆM, CHƯA ĐƯỢC DUYỆT]". Chỉ có test `RELEASE_GATE=1` thất bại. Nếu merge vào môi trường tự triển khai, người dùng thật sẽ thấy nội dung này ⇒ PR phải giữ **Draft**.
- **EXIF/GPS:** PDF nhiều trang được ghép từ ảnh vẽ lại qua canvas và không có Info dictionary (đã kiểm bằng probe và kiểm tra trình duyệt); việc không có EXIF trong JPEG nhúng **chưa được kiểm trực tiếp**. **Một trang gửi ảnh gốc nên EXIF/GPS của ảnh gốc (nếu có) được giữ**, giống luồng ảnh đơn hiện có. Không được nói "mọi ảnh đều bị bỏ metadata".
- Không lưu ảnh ở đâu (không IndexedDB/localStorage); object URL bị thu hồi khi dọn (riêng "Xem lớn" thu hồi sau 60 s).

### Khác biệt thấy được so với luồng cũ (cần owner xác nhận)

1. Ô xác nhận dữ liệu bắt buộc trước khi Bắt đầu (D-2).
2. Nút camera cũ "Chụp ảnh" thay bằng "Chụp từng trang" khi trình duyệt hỗ trợ nhiều trang (D-1).
3. "Dừng tạo PDF"/"Hủy tải lên" nằm phía trên Bắt đầu; chạm trong 600 ms đầu bị bỏ qua (trước đây hủy ngay).
4. Đường tệp đơn xóa tệp đã chọn và bỏ tích ô xác nhận khi review kết thúc hoặc Quay lại.

### Rủi ro

- Upload không idempotent: lỗi mạng sau khi server đã lưu có thể tạo hợp đồng trùng khi thử lại (ghi chú "Chưa xác nhận được kết quả tải lên…" nhắc kiểm tra mục Hợp đồng, chỉ ở chế độ nhiều trang).
- `pdf-lib` 1.17.1 không được bảo trì từ 2021 (chỉ dùng để ghi PDF từ JPEG tự tạo).
- Hành vi trên điện thoại thật (bộ chọn ảnh, camera, bộ nhớ, nền/khóa màn hình, HEIC) chưa được kiểm chứng.

### Giới hạn đã biết

Xem [bảng đối chiếu](2026-11-12-multi-page-contract-input-spec-reconciliation.md) mục 4 (13 mục), gồm: chọn tệp không hợp lệ ở chế độ tệp đơn vẫn xóa trạng thái thử lại (có từ base); thông báo xóa trang không đọc lại khi trùng nội dung; không tải trước `pdf-lib`; Android có thể hủy tab khi chụp nhiều lần; timeout 180 s hiện chữ "không kết nối được"; kiểm tra trình duyệt là giả lập desktop.

### Trước khi phát hành (blocker)

- [ ] G-PRIV: owner cung cấp nội dung thông báo đã duyệt + URL chính sách; `RELEASE_GATE=1` đạt.
- [ ] G-MOBILE: M1–M10 trên ≥ 1 Android Chrome và ≥ 1 iOS Safari thật, kèm thiết bị/phiên bản và bằng chứng.
- [ ] Owner xác nhận các khác biệt thấy được ở trên và ghi nhận G-PDF / G-REGRESSION.
- [ ] Quyết định về `npm audit` (G-DEP).

## ✅ Checklist trước khi yêu cầu Review
- [x] Mã nguồn tuân thủ coding style và quy ước đặt tên của dự án.
- [x] Đã chạy linter và type check cục bộ thành công (không có cảnh báo/lỗi mới).
- [x] Không vô tình commit file `.env`, API key, token hay thông tin nhạy cảm.
- [x] Đã viết/cập nhật kiểm thử tự động cho các luồng logic quan trọng (nếu có).
- [ ] Các kịch bản kiểm thử trong GitHub Actions CI chạy thành công (green build). *(chưa push, chưa có CI)*
- [x] Đã cập nhật tài liệu liên quan trong `docs/` nếu có thay đổi về API/Database. *(không đổi API/DB; tài liệu tính năng nằm trong `docs/superpowers/`)*

### Checklist cho người review
- [ ] `git diff f833501..HEAD` không chạm `backend/**`, `docs/api/**`, `reviewApi.ts`; thay đổi `useLiveReview.ts` chỉ là cộng thêm.
- [ ] Đường tệp đơn: byte/tên/`Content-Type` không đổi (xem `legacy-upload.check.js`).
- [ ] Không lưu ảnh/PDF vào bộ nhớ trình duyệt; object URL được thu hồi.
- [ ] Không có tuyên bố riêng tư/pháp lý chưa được duyệt; thông báo dữ liệu có nhãn thử nghiệm.
- [ ] Không có kết luận "tương thích Android và iOS": mọi nền tảng di động UNVERIFIED.
- [ ] PR giữ Draft cho tới khi G-PRIV và G-MOBILE được giải quyết.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_014x2pZLP71dKvKr1rwzAeLo
