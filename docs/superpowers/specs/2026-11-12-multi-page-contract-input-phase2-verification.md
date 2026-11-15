# Báo cáo xác minh Phase 2: nhập hợp đồng nhiều trang (Tasks 18–24)

**Ngày:** 2026-11-14. **Nhánh:** `feat/mobile-multi-page-contract-input`, base `f833501` (từ `origin/dev`), HEAD mã `3077bc6`.
**Phạm vi:** chỉ frontend; không đổi backend, API, database. Không push, không merge, chưa tạo PR.
**Nguyên tắc:** chỉ ghi kết quả đã quan sát. Kiểm tra trình duyệt là **giả lập desktop** (Playwright Chromium 158 / WebKit 27.2 trên Windows), **không phải bằng chứng thiết bị di động thật**. Agent không tự chuyển cổng sang PASS.

Tài liệu liên quan: [spec](2026-11-12-multi-page-contract-input-design.md), [plan](../plans/2026-11-12-multi-page-contract-input.md), [báo cáo Phase 0](2026-11-12-multi-page-contract-input-phase0-findings.md), [bảng đối chiếu spec/plan](2026-11-12-multi-page-contract-input-spec-reconciliation.md), [QA di động](2026-11-12-multi-page-contract-input-mobile-qa.md), [QA thiết bị Phase 0](2026-11-12-multi-page-contract-input-device-qa.md), [nội dung Draft PR](2026-11-12-multi-page-contract-input-draft-pr.md).

## 1. Kết luận ngắn

- Tính năng đã triển khai và **xanh trên desktop**: unit, lint, type check, build, kiểm tra trình duyệt Chromium + WebKit, probe tương thích backend.
- **G-MOBILE BLOCKED:** chưa có kết quả M1–M10 trên Android Chrome và iOS Safari thật kèm thiết bị và bằng chứng. Owner báo "đã thử xong" nhưng không có nhật ký/tệp đi kèm (xem [QA di động](2026-11-12-multi-page-contract-input-mobile-qa.md) mục 13).
- **G-PRIV BLOCKED:** thông báo dữ liệu vẫn là nội dung thử nghiệm; test `RELEASE_GATE=1` thất bại theo thiết kế; **không có cơ chế chặn lúc build**.
- Ngoại lệ bundle (+3.8% chunk đầu) được owner duyệt cho riêng tính năng này.
- **Khuyến nghị:** mở **Draft PR vào `dev`** là hợp lý để review. **Không** khuyến nghị merge vào môi trường triển khai tự động hay sản xuất cho tới khi G-PRIV và G-MOBILE được giải quyết (D-7).

## 2. Commit theo task (`f833501..3077bc6`, 50 commit)

| Nhóm / task | Commit |
|---|---|
| Thiết kế và kế hoạch | `bf29830`, `ce5e74e`, `e30674a`, `a9736e6`, `46408bd` |
| Phase 0 (Tasks 1–6: báo cáo, quy trình thiết bị, fixtures, probe; bằng chứng iPhone) | `c9c1bd1`, `f83b16c`, `ea0f354`, `e4befd0`, `3e46115`, `014769b` |
| Task 7 — `pdf-lib@1.17.1` ghim chính xác | `d7c16a7` |
| Task 8 — giới hạn, lỗi, bộ đếm tài nguyên | `95e6ee5` |
| Task 9 — trạng thái danh sách trang | `c36a76b` |
| Task 10 — cache PDF đã chuẩn bị, chặn đua bất đồng bộ | `d8c9d37` |
| Task 11 — rasterizer | `d8a65bf` |
| Task 12 — tạo PDF (nạp động) | `2539dd7` |
| Task 13 — chọn tệp gửi | `eee7447`, `b8f56ce` (vòng sửa review) |
| Task 14 — thông báo dữ liệu thử nghiệm + ô xác nhận | `8d465ba` |
| Task 15 — thông điệp | `1d19467` |
| Task 16 — hàng đợi thumbnail, hook, `PageList` | `152859d`, `4d35b22` |
| Task 17 — cổng bắt đầu, tích hợp luồng, cập nhật kiểm tra trình duyệt | `1df8b70`, `b95a330`, `1d019ce` |
| Review cuối Phase 1 | `042c00b` |
| Task 18 — tương thích backend (G-PDF) | `5563c40`, `ad02b5a` (vòng sửa) |
| Task 21a — sáu sửa trước kiểm tra trình duyệt | `3c5e105`, `09c537c`, `cb56385`, `2ddb26f`, `bed60b7`, `212321a`, `8656739` |
| Task 19 — kiểm tra trình duyệt cho tính năng | `3901dfd`, `286da86`, `25b2e5e` |
| Task 20 — hồi quy đường cũ (G-REGRESSION) | `66ec18f`, `a42bd43` |
| Task 21b — hồi quy đầy đủ | (chỉ bằng chứng, không commit) |
| Task 22 — bộ QA thiết bị + tài liệu | `0440709`, `a5d16f5`, `5459fdf`, `e3e1d15`, `11cffba` |
| Task 23 — review độc lập và sửa | `33828da`, `b976a34`, `088d989`, `3077bc6` |
| Task 24 — tài liệu | commit tài liệu của task này (sau `3077bc6`) |

## 3. Lịch sử review (Phase 2)

| Review | Phát hiện chính | Sửa |
|---|---|---|
| Task 18 | Important: probe chưa khẳng định kích thước render = `rect × 2` = pixel khai báo, và chưa kiểm lý do từ chối | `ad02b5a`: ACCEPT phải khớp kích thước; REJECT phải là `document_exceeds_review_limits`; tự kiểm 8/8 |
| Task 21a | Important I1: giải phóng nguồn ngay khi review mở làm mất khả năng "Thử lại" sau lỗi polling; M4: lời ghi chú đổ lỗi cho kết nối dù cũng dùng cho 502/503/504 | `212321a` (chỉ giải phóng khi review kết thúc / Quay lại / thay nguồn), `8656739` (lời trung tính) |
| Task 19 | Sai khác sản phẩm: dòng lỗi không nêu tên tệp (spec §8); các kiểm tra lỏng (every() rỗng, 108 MP N/A…) | `286da86` (dòng lỗi nêu tên tệp), `25b2e5e` |
| Task 20 | Important: thiếu JSON bằng chứng; không so số lần poll; kiểm multipart trên WebKit bị bỏ qua im lặng; hai lỗi chập chờn lần chạy đầu | `a42bd43` (so poll, nhánh N/A WebKit, ổn định hóa) |
| Task 22 (bộ QA) | Chứng chỉ là CA gốc tự ký: phải bắt buộc gỡ tin cậy trên iOS; route điều khiển QA không nên lộ ra LAN; kiểm `.env`; khớp SAN chính xác; lỗi giả lập không được bị tiêu bởi upload bị từ chối; v.v. | `5459fdf`, `e3e1d15`; `11cffba` (cache Vite riêng cho bộ QA, phát hiện khi chạy song song) |
| Task 23 (spec + chất lượng) | Không có Critical. M1 (Important): chọn tệp không hợp lệ sau một lỗi làm mất hợp đồng và `Idempotency-Key` đang chờ thử lại ⇒ review thứ hai (tốn phí). M2: sau khi xóa trang, focus vào nút "Xóa" của trang kế bên. M3: control đang focus có thể nằm dưới thanh dính đáy | `33828da` (M1, kèm kiểm tra: lỗi tạo review và lỗi upload không rõ kết quả; đối chứng với tệp hợp lệ), `b976a34` (M2, M3) |
| Task 23 (review lại `33828da..11cffba`) | **Regression do chính `b976a34` gây ra:** `scrollIntoView` trên mọi lần focus + `scroll-padding-bottom` làm danh sách cuộn ~122 px giữa mousedown và mouseup trên Chromium, nên click vào "Chuyển trang lên"/"Xóa trang" nằm ngay trên thanh bị mất. Kiểm tra `contract-review-flow` thất bại trên WebKit do cách kiểm. Một điều kiện chết, một chú thích sai | `088d989` (chỉ cuộn khi focus từ bàn phím `:focus-visible`; kiểm tra con trỏ mới), `3077bc6` (kiểm tra chờ focus ổn định) |

Bằng chứng RED/GREEN của Task 23:
- M1: bỏ dòng sửa ⇒ `I.invalid-file-after-create-failure-keeps-retry` và `I.invalid-file-after-ambiguous-upload-keeps-retry` FAIL trên WebKit (28/30); có dòng sửa ⇒ 30/30.
- Lỗi click: `multi-page-pointer.check.js` trên mã `b976a34`: Chromium **4/8 FAIL** (cả bốn lần nhấn chuột; danh sách cuộn 122 px); sau `088d989`: 8/8 trên Chromium và WebKit. Giới hạn: chạm cảm ứng giả lập (`tap()`) và WebKit (không focus nút khi click) **không** tái hiện lỗi; ảnh hưởng tới chạm thật chưa kiểm.
- Focus bàn phím không bị thanh che: tắt cuộn bàn phím ⇒ `I.focused-row-control-clear-of-bottom-bar` FAIL trên WebKit (2 control bị che); bật lại ⇒ PASS.
- Lần review lại sau `088d989`/`3077bc6` không được ghi trong tài liệu này.

## 4. Lệnh đã chạy và kết quả (lượt hồi quy cuối, mã tại `3077bc6`)

Từ `frontend/`, máy Windows của owner, Node 24.15.0:

| Lệnh | Kết quả |
|---|---|
| `node --test --experimental-strip-types "tests/**/*.test.ts"` | 289 test: 287 pass, 0 fail, 2 skipped (test cổng phát hành và test phát PDF mẫu chỉ chạy khi có biến môi trường) |
| `RELEASE_GATE=1 node --test --experimental-strip-types "tests/**/*.test.ts"` | chỉ test cổng phát hành thất bại ("release gate: the shipped notice is approved and releasable") ⇒ **G-PRIV BLOCKED** |
| `node --test tests/qa/mock-backend.test.mjs` | 5/5 pass |
| `npm run lint` | exit 0 |
| `npx tsc -b` | exit 0 |
| `npm run build` | chunk đầu `index-*.js` **662.24 kB (gzip 189.05 kB)**; `pdf-lib` `es-*.js` **428.09 kB (gzip 178.30 kB)**, nạp động. Base `f833501` dựng lại trong worktree tạm (đã xóa): **638.07 kB (gzip 180.30 kB)** |

Kiểm tra trình duyệt (`playwright-cli run-code --filename=tests/browser/<tên>.check.js`, dev server 5182 với giá trị public giả, mọi request được mock trong trình duyệt):

| Kiểm tra | Chromium 158 | WebKit 27.2 |
|---|---|---|
| multi-page-input | 19/19 | 19/19 |
| multi-page-lifecycle | 30/30 | 30/30 |
| multi-page-rasterizer | 9/9 | 9/9 |
| multi-page-pointer | 8/8 | 8/8 |
| legacy-upload (bản tính năng) | 40/40 | 40/40 |
| contract-review-flow | đạt ở mọi chiều rộng (320–430), bước rapid, zoom 160/195/215 | đạt như Chromium |

Các kiểm tra trình duyệt cũ hơn (final-audit, fullscreen, landlord-mobile, …) chạy lần cuối ở Task 21b (Chromium 17/17) và **không** chạy lại sau các sửa của Task 23. Baseline `legacy-upload` trên `f833501` chạy ở Task 20 (38 PASS + 2 N/A mỗi engine).

Tương thích backend (G-PDF), chạy lại ở Task 24 (thư mục tạm đã xóa):
- `PDF_COMPAT_OUT=<tạm> node --test --experimental-strip-types tests/compat/emit-sample-pdfs.test.ts`: 5/5 pass.
- Probe (cwd `backend`, `PYTHON_DOTENV_DISABLED=1`, interpreter `.venv` của backend với `-I`, `PDF_COMPAT_IN=<tạm>`): **RESULT: PASS 7/7**. Chấp nhận 1950×2600 (1, 2, 5 trang), 2500×2200, đúng 3000×2000 (6 000 000 px), render = khai báo; từ chối 3001×2000 và 5 × 2600×2600 với `document_exceeds_review_limits`; cấu trúc OK (không metadata, không đối tượng cấm).
- `PDF_PROBE_MODE=self-check`: **SELF-CHECK: PASS 8/8**.
- Giới hạn: PDF mẫu dựng từ một JPEG nhỏ kéo giãn theo kích thước khai báo; PDF thật từ thiết bị chỉ có từ Phase 0 (iPhone, trang spike). Desktop harness của bộ QA (Task 22) gửi PDF 2 trang thật qua giao diện và probe chấp nhận 9/9 PDF (desktop, không phải thiết bị).

## 5. Cổng

| Cổng | Bằng chứng | Trạng thái |
|---|---|---|
| **G-PDF** | Phase 0: owner duyệt chuyển Phase 1; Task 18 probe 7/7 + tự kiểm 8/8 (chạy lại Task 24); PDF từ giao diện trên desktop được probe chấp nhận | Bằng chứng đủ trên desktop/probe; **chờ owner ghi nhận**. Chưa có PDF từ giao diện thật trên điện thoại |
| **G-DEP** | Owner duyệt ghim `pdf-lib@1.17.1`, nạp động (chunk riêng); `npm audit`: 10 lỗi moderate trước và sau khi ghim | **Chưa đạt** tiêu chí `npm audit = 0`; thư viện không được bảo trì từ 2021 |
| **G-MOBILE** | Chưa có M1–M10 trên Android Chrome và iOS Safari thật kèm thiết bị/bằng chứng; báo cáo chung của owner không có nhật ký/tệp; bằng chứng iPhone Phase 0 là một phần, trên trang spike | **BLOCKED** |
| **G-PRIV** | Thông báo thử nghiệm; `RELEASE_GATE=1` thất bại; không có URL chính sách; không chặn lúc build | **BLOCKED** |
| **G-REGRESSION** | Task 20 so với base `f833501` (40 kiểm tra, cả hai engine) + hồi quy cuối xanh trên desktop | Tối đa **"đạt có điều kiện trên desktop"**: còn chờ owner xác nhận các khác biệt thấy được (cửa sổ 600 ms của Dừng/Hủy, thay nút camera cũ, đường tệp đơn xóa tệp + bỏ tích sau review kết thúc), hành vi trên thiết bị thật (thuộc G-MOBILE), và owner ghi nhận |
| Bundle (plan Task 21, tiêu chí 12) | +24.2 kB (+3.8%) chunk đầu, vượt ±1% | **Ngoại lệ được owner duyệt** (2026-11-14), chỉ cho tính năng này |

## 6. Chưa chạy / chưa kiểm chứng

- Mọi hạng mục thiết bị thật M1–M10 (Android Chrome, iOS Safari, Samsung Internet, iOS Chrome): **UNVERIFIED**.
- Hiệu năng/bộ nhớ trên điện thoại: chưa đo.
- EXIF/GPS trong luồng JPEG nhúng của PDF nhiều trang: chưa có test đọc đoạn APP1 (xem bảng đối chiếu mục 2).
- Các kiểm tra trình duyệt cũ hơn chưa chạy lại sau Task 23 (xem mục 4).
- Ctrl+C thật trong cửa sổ console của bộ QA; lỗi giả lập timeout trên WebKit.
- Tác động của lỗi click (đã sửa ở `088d989`) đối với chạm thật trên điện thoại.

## 7. Giới hạn đã biết

Danh sách đầy đủ: [bảng đối chiếu](2026-11-12-multi-page-contract-input-spec-reconciliation.md), mục 4.
