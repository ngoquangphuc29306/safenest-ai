# Quy trình kiểm tra trên thiết bị thật (Task 5, do owner thực hiện)

> Lưu ý: mã spike (`frontend/spike/`: `feasibility.html`, `receiver.mjs`, `large-image-check.js`, ...) KHÔNG nằm trên nhánh này mà nằm trên nhánh bỏ đi `spike/multipage-pdf-feasibility`; chạy các lệnh dưới đây từ worktree của nhánh đó. Probe PDF của backend nằm tại `frontend/tests/compat/backend_pdf_probe.py`, fixtures tại `frontend/tests/fixtures/pages/`. `PHASE0_NOTES.md` được thay bằng `2026-11-12-multi-page-contract-input-phase0-findings.md`.

Chỉ máy thật mới tính cho G-MOBILE. Playwright Chromium/WebKit trên PC là giả lập, không phải bằng chứng thiết bị.
**Nền tảng không thử = UNVERIFIED.** Bắt buộc: Android Chrome và iOS Safari (mỗi nền tảng một máy). Tùy chọn (smoke): Samsung Internet, iOS Chrome.
Dùng dữ liệu giả, không dùng hợp đồng thật.

## 1. Chuẩn bị (trên PC, từ thư mục `frontend`)

1. PC và điện thoại cùng Wi-Fi. Lấy IP LAN của PC (`ipconfig`).
2. Terminal 1: `npx vite --host --port 5190 --strictPort`
3. Terminal 2: `node spike/receiver.mjs` (cổng 8787, in ra đường dẫn file PDF đã lưu; lưu vào thư mục tạm của OS).
4. Windows Firewall có thể chặn: cho phép `node.exe` trên mạng Private (cổng 5190 và 8787).
5. Trên điện thoại mở `http://<IP LAN>:5190/spike/feasibility.html`; ô receiver điền `http://<IP LAN>:8787/pdf`.
6. Lưu ý: HTTP trên LAN **không phải secure context** (không có `crypto.subtle`, một số API có thể khác HTTPS); receiver là **khác origin** nên đã trả CORS `*` và xử lý `OPTIONS`. Kết quả cuối vẫn phải xác nhận trên bản HTTPS ở Task 22.
7. **An toàn:** receiver và `vite --host` mở cổng ra LAN, không xác thực, CORS `*`, không giới hạn số request. Chỉ dùng trên Wi-Fi riêng tin cậy, chỉ chụp trang in giả (không hợp đồng thật), tắt cả hai server ngay sau phiên, rồi xóa các thư mục `spike-pdf-*` trong thư mục tạm của OS.

## 2. Chép fixture vào điện thoại

Fixture ở `frontend/tests/fixtures/pages/`: `orientation-1..8.jpg`, `huge-8000x6000.jpg` (48 MP), `huge-12000x9000.jpg` (108 MP), `transparent.png`, `fake.heic`, `fake.heif`, `corrupt.jpg`.
Bộ worst-case 5 ảnh 12 MP khó nén: `python frontend/tests/fixtures/make_page_fixtures.py --worst-case <thư mục trống>` (không commit).
Chép vào **thư viện ảnh** (Android: cáp USB/Drive vào `Pictures`; iOS: AirDrop hoặc Files rồi "Lưu vào Ảnh"; nếu thư viện đổi tên/định dạng, ghi lại). Chụp thêm ảnh camera thật (dọc và ngang) và 5 ảnh vừa chụp.

## 3. Danh sách thao tác (giống nhau cho mọi thiết bị)

Mỗi bước ghi PASS / FAIL / NOT-TESTED + ghi chú. Trang hiển thị dòng `LIVE objectUrls=.. canvases=..` ngay trên vùng kết quả (cập nhật mỗi giây và sau mỗi lần chạy); không cần devtools.

| # | Thao tác | Ghi nhận |
|---|---|---|
| 1 | Chọn `orientation-1..8.jpg` (8 tệp, `multiple`), bấm "Run EXIF check" | Bộ chọn có cho chọn nhiều không; EXIF 8/8: `outW x outH` = 400x240 và `inkCentroid` cả hai < 0.5; ghi hướng sai nếu có |
| 2 | Chọn ảnh camera thật dọc và ngang, chạy EXIF | Hướng đúng không; kích thước đầu ra |
| 3 | Tạo PDF 5 trang từ 5 ảnh 12 MP trong thư viện ("Make PDF and send") | `pdfBytes`, `status` 200, dung lượng <= 20 MiB, bộ đếm sau đó |
| 4 | Như 3 với 5 ảnh vừa chụp | như trên |
| 5 | `huge-8000x6000.jpg` (48 MP), **3 lần liên tiếp** | Một trong: hạ cỡ thành công (kích thước), báo lỗi trên trang, hoặc tab crash/tải lại. Không yêu cầu thành công trên máy ít RAM |
| 6 | `huge-12000x9000.jpg` (108 MP), **3 lần liên tiếp**; thêm ảnh 48/108 MP từ camera nếu máy hỗ trợ | như bước 5 |
| 7 | `capture`: tick ô "capture (camera, one photo)" rồi chụp từng ảnh một qua camera, chạy EXIF | Quay lại trình duyệt sau camera: **Android ghi tab có bị tải lại/hủy không, trang/tệp đã chọn có mất không** |
| 8 | HEIC/HEIF thật (iPhone mặc định) và tệp có `type` rỗng (đổi tên mất phần mở rộng hoặc tệp từ Files) | Tệp trả về là gì: tên, MIME `type`, có bị chuyển sang JPEG không; kết quả decode (báo lỗi hay thành công) |
| 9 | Bắt đầu tạo PDF (5 ảnh), **đưa trình duyệt xuống nền** vài giây rồi quay lại | Tạo PDF có hoàn tất/bị hủy; tab có tải lại không |
| 10 | Tạo PDF, **tắt mạng giữa lúc upload**, rồi bật lại và thử lại | Lỗi hiển thị rõ; thử lại thành công; bộ đếm = 0 |
| 11 | Chạy `corrupt.jpg`, `fake.heic`, `fake.heif`, `transparent.png` | Lỗi báo rõ, không treo; nền PNG trong suốt thành trắng (`corner` = 255,255,255,255) |
| 12 | Sau mỗi nhóm bước, đọc dòng `LIVE ...` | Phải về `objectUrls=0 canvases=0` |

Bước 4 của brief: PDF từ mỗi thiết bị đến receiver (đường dẫn in ở terminal 2). Gửi PDF đó cho agent để chạy probe Task 2 (`backend_pdf_probe.py`, xem báo cáo findings).

## 4. Ghi nhận bộ nhớ: tách bạch, không trộn

**Quan sát hành vi an toàn (BẮT BUỘC):**
(a) Bộ đếm `window.__spike` / dòng `LIVE` về 0 (chỉ chứng minh đã nhả tham chiếu, **không** chứng minh bộ nhớ được thu hồi);
(b) qua 3 lần liên tiếp: tab không tự tải lại/crash không giải thích được, giao diện còn dùng được, lỗi được báo rõ.

**Đo bằng công cụ (TÙY CHỌN):** nếu có thì ghi đỉnh và mức sau dọn.
- iOS: Safari Web Inspector trên Mac (Develop > thiết bị > Timelines/Memory).
- Android: Chrome remote debugging qua USB (`chrome://inspect`), hoặc `adb shell dumpsys meminfo <gói trình duyệt>` (ví dụ `com.android.chrome`, `com.sec.android.app.sbrowser`).
- Heap snapshot **không** thể hiện bộ nhớ giải mã bitmap/native/GPU nên không đủ để kết luận bộ nhớ đã thu hồi.
Không tuyên bố "bộ nhớ đã được thu hồi" nếu thiếu đo bằng công cụ; ghi rõ giới hạn đó.

## 5. Ghi gì cho mỗi thiết bị

Kiểu máy; OS + phiên bản; trình duyệt + phiên bản; RAM (nếu biết); PASS/FAIL/NOT-TESTED từng bước; ghi chú; ảnh chụp màn hình (không chứa dữ liệu nhạy cảm, chỉ dùng dữ liệu giả).

## 6. Bảng kết quả (mỗi thiết bị một dòng)

| Thiết bị | OS | Trình duyệt + phiên bản | RAM | EXIF 8/8 | PDF 5 trang 12 MP (MiB, probe) | 48 MP (x3) | 108 MP (x3) | capture + quay lại app | HEIC/HEIF và `type` rỗng | Nền/offline | Bộ đếm = 0 | Crash/tải lại | Đo bộ nhớ (tùy chọn) | Ghi chú |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Android (Chrome) | | | | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | | |
| iOS (Safari) | | | | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | | |
| Samsung Internet (tùy chọn) | | | | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | | |
| iOS Chrome (tùy chọn) | | | | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | | |

> Ghi chú (Task 24, 2026-11-14): bảng này chưa được điền. Lượt chạy iPhone 12 Pro Max / iOS 27 / Safari trên trang spike (2026-11-13) được ghi trong [báo cáo Phase 0](2026-11-12-multi-page-contract-input-phase0-findings.md), mục 5; đó là bằng chứng một phần, không phải giao diện đã giao. QA thiết bị cho giao diện thật theo [tài liệu QA di động](2026-11-12-multi-page-contract-input-mobile-qa.md) (Task 22); G-MOBILE vẫn BLOCKED.

Tiêu chí chấp nhận (đề xuất) cho mỗi nền tảng chính: không crash/tải lại không giải thích được; bộ đếm = 0; EXIF 8/8 hoặc ghi hướng sai; PDF thật qua probe; hành vi HEIC/HEIF và `type` rỗng được ghi lại. **G-MOBILE không PASS nếu thiếu một trong hai nền tảng chính.**
