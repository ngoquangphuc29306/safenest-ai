# Báo cáo Phase 0: nhập hợp đồng nhiều trang bằng ảnh (bằng chứng và cổng sang Phase 1)

Ngày: 2026-11-13. Báo cáo này chỉ trình bày bằng chứng quan sát được; **agent không quyết định cổng, owner duyệt**. Không có cổng nào được đánh PASS trong tài liệu này. Phase 1 chưa bắt đầu.

## 1. Phạm vi, nhánh, commit

- Spike chạy trên nhánh bỏ đi `spike/multipage-pdf-feasibility` (không merge), base `46408bd`. Chỉ frontend (`frontend/spike/`, `frontend/tests/fixtures/`); không sửa `backend/**`, `docs/api/**`, migration hay `frontend/src/**`.
- Dữ liệu giả, không hợp đồng thật; không gọi OCR trả phí/Gemini (D-4); không đọc `.env`.
- Commit theo task:

| Task | Nội dung | Commit (spike) |
|---|---|---|
| 1 | G-DEP: pin `pdf-lib@1.17.1`, bundle, audit | `a323f18` |
| 3 | Fixtures, EXIF/nền trong suốt/hạ cỡ (giả lập) | `93cab4d`, `44b8a19` (vòng sửa) |
| 2 | G-PDF: PDF của pdf-lib so với backend thật | `135feac` |
| 4 | Độ nét cục bộ | `1408ed7` |
| 5 | Chạy giả lập ảnh lớn, worst-case, quy trình thiết bị | `13f6a89` |
| 6 | Báo cáo này, sao chép sang nhánh tính năng; vòng sửa sau review cuối | spike `c663285` + vòng sửa review cuối (commit ngay sau); tính năng `c9c1bd1` + vòng sửa review cuối |

Thứ tự thực hiện 1, 3, 2, 4, 5, 6. Task 6 sao chép tài liệu này, fixtures + generator, `backend_pdf_probe.py` (tại `frontend/tests/compat/`) và quy trình thiết bị sang nhánh `feat/mobile-multi-page-contract-input` trong một commit chỉ gồm tài liệu và tài sản kiểm thử.

## 2. G-DEP: phụ thuộc `pdf-lib`

Bằng chứng (một máy Windows, Vite 8.3.5; gzip theo báo cáo của Vite):

- Pin chính xác: `"pdf-lib": "1.17.1"` trong `package.json` (không `^`), cài bằng `npm install --save-exact`.
- Lockfile chỉ thêm 43 dòng, 5 gói: `pdf-lib 1.17.1`, `@pdf-lib/standard-fonts 1.0.0`, `@pdf-lib/upng 1.0.1`, `pako 1.0.11`, `tslib 1.14.1` lồng riêng (tslib 2.8.1 sẵn có của supabase không đổi).
- Giấy phép: pdf-lib MIT; standard-fonts MIT; upng MIT; pako (MIT AND Zlib); tslib 1.14.1 0BSD.
- Chunk khởi tạo (production, `npm run build`) **không đổi**: `index-vd85z4y8.js` 638,07 kB / 180,30 kB gzip trước và sau khi cài (cùng hash nội dung; `src` chưa import pdf-lib; `vite.config.ts` không sửa).
- Chunk động (build spike, `import('pdf-lib')`): `es-DXmJ8ino.js` 428,63 kB / 178,48 kB gzip (gồm pako, upng, fonts, tslib); entry spike 2,35 kB / 1,15 kB. Chi phí khoảng 178 kB gzip chỉ trả khi dùng lần đầu.
- `npm audit`: pdf-lib và phụ thuộc của nó thêm **0** advisory. Trước và sau khi cài đều 10 moderate, 0 high/critical, cùng các gói (eslint, `@eslint/*`, `@typescript-eslint/*`, minimatch). Đã xác nhận 10 advisory này cũng có trên nhánh tính năng khi chưa có pdf-lib. Tiêu chí "audit = 0" của brief **không đạt theo nghĩa đen**; xem phát hiện riêng cho owner (mục 12).
- Rủi ro bảo trì: pdf-lib 1.17.1 phát hành lần cuối năm 2021, upstream không còn bảo trì. Trạng thái ghi nhận: **"đã pin; rủi ro bảo trì được ghi nhận"**. Đây không phải là việc owner đã chấp nhận.

Kết luận bằng chứng: đáp ứng tiêu chí G-DEP về pin, lockfile, giấy phép, chunk khởi tạo không đổi, 0 advisory do pdf-lib. Trạng thái G-DEP vẫn BLOCKED chờ owner duyệt và xác nhận trên thiết bị.

## 3. G-PDF: PDF do pdf-lib tạo so với backend thật

Cách chạy: `node frontend/spike/make-pdfs.mjs <tmp>` rồi `backend_pdf_probe.py` (cwd = `backend`, `PYTHON_DOTENV_DISABLED=1`, `python -I`). Trang tạo bằng `PDFDocument.create({ updateMetadata: false })`, `embedJpg`, `drawImage`; JPEG DCT thật từ Pillow; khổ trang (pt) = pixel / 2. Giới hạn backend đọc được: 5 trang, 6.000.000 px/trang, scale 2, PyMuPDF 1.27.1.

**Bằng chứng độc lập là PyMuPDF và pypdf strict, chạy qua chính các hàm của backend** (`validate_file`, review budget, `DigitalPdfExtractor.render_pages`), cộng kiểm tra cấu trúc bằng parser (không so chuỗi thô). Một PDF đối chứng do PyMuPDF tạo (có Producer/Title) bị cờ PROBLEMS, chứng minh kiểm tra cấu trúc có thể fail. `pdf-meta-check.mjs` trên PDF 5 trang: không có Info dict.

| Tệp | Dung lượng | Trang | validate_file (pypdf strict) | Route | Review budget | Chi tiết | Cấu trúc |
|---|---|---|---|---|---|---|---|
| 01_2600x1950 | 2,61 MiB | 1 | ACCEPT | OCR | ACCEPT | render=(2600,1950)=img; rect*2=img | OK |
| 02_1950x2600 | 2,61 MiB | 1 | ACCEPT | OCR | ACCEPT | render=(1950,2600)=img | OK |
| 03_2500x2200 (5,5 Mpx) | 2,84 MiB | 1 | ACCEPT | OCR | ACCEPT | render=(2500,2200)=img | OK |
| 04_2600x2600 (reject) | 3,48 MiB | 1 | ACCEPT | OCR | REJECT `document_exceeds_review_limits` | rect=(1300,1300), px=6.760.000 | OK |
| 05_3000x4000 pt=px (reject) | 6,18 MiB | 1 | ACCEPT | OCR | REJECT `document_exceeds_review_limits` | rect=(3000,4000), px=48.000.000 | OK |
| 06_page 1500x1000 pt (biên) | 3,09 MiB | 1 | ACCEPT | OCR | ACCEPT | render=(3000,2000)=img, đúng 6.000.000 px | OK |
| 07_page 1500,5x1000 pt (reject) | 3,09 MiB | 1 | ACCEPT | OCR | REJECT `document_exceeds_review_limits` | rect=(1500,5;1000), px=6.002.000 | OK |
| 08_1 trang | 2,61 MiB | 1 | ACCEPT | OCR | ACCEPT | render=(1950,2600)=img | OK |
| 09_5 trang | 13,06 MiB | 5 | ACCEPT | OCR | ACCEPT | render=(1950,2600) x5 | OK |
| 10_6 trang (reject) | 15,67 MiB | 6 | ACCEPT | OCR | REJECT `document_exceeds_review_limits` | 6 trang, px=5.070.000 | OK |

"render=img" nghĩa là kích thước render bằng kích thước ảnh nhúng (sai số ±1 px, đã kiểm tra True). Biên 6.000.000 px **gồm cả** giá trị bằng (06 được chấp nhận); chỉ > 6.000.000 bị từ chối (04, 05, 07). 6 trang bị từ chối (10). Mọi PDF qua `validate_file`, đi vào đường OCR toàn tài liệu; kiểm tra cấu trúc (PyMuPDF + pypdf) xác nhận: không mã hóa (`is_encrypted`), không tệp nhúng, không form, các khóa catalog `OpenAction`, `AA`, `Names`, `AcroForm`, `JavaScript`, `Metadata` (luồng XMP) và `Outlines` đều vắng (đã thêm `Metadata`/`Outlines` vào danh sách cấm ở vòng sửa review cuối và chạy lại cả 10 PDF, bảng kết quả không đổi), không văn bản, 1 ảnh DCT mỗi trang, rotation 0, `doc.metadata` (Info) rỗng và pypdf không thấy Info dict.

Lưu ý chế độ lưu: `make-pdfs.mjs` dùng `save()` mặc định (có object stream), còn `feasibility.ts` dùng `useObjectStreams: false`; cả hai đều được backend chấp nhận. Phase 1 `buildContractPdf` phải chọn đúng một chế độ và Task 18 phải kiểm thử chính chế độ đó.

**Worst-case 5 trang x 12 MP khó nén** (nhiễu, chuẩn hóa về 2600x1950 = 5,07 Mpx/trang, **không phải** đúng ngưỡng 5,5 Mpx; JPEG 0,85; chỉ đo bộ mã hóa JPEG của desktop: Pillow, Chromium, WebKit, chưa có bộ mã hóa điện thoại). Ngoại suy tuyến tính lên 5,5 Mpx/trang cho khoảng 15,1 MiB:

| Nguồn | PDF | Kết quả backend probe |
|---|---|---|
| Pillow (ảnh nguồn ~14,08 MB/ảnh) | 14.480.344 B = **13,81 MiB** | ACCEPT, OCR, budget ACCEPT, render 2600x1950 x5, cấu trúc OK |
| Chromium (qua luồng make-PDF tới receiver, HTTP 200) | 14.604.290 B = **13,93 MiB**, 4,2 s | giống trên |
| WebKit (như trên) | 14.345.256 B = **13,68 MiB**, 3,2 s | giống trên |

**Đường lỗi an toàn khi > 20 MiB KHÔNG được thực hiện** (worst-case chỉ khoảng 14 MiB; nhiễu Pillow chỉ là thay thế cho ảnh khó nén, không phải kho ảnh thật). Đường này sẽ được kiểm ở Phase 1 Task 12 bằng test `maxBytes`.

Kết luận bằng chứng: spike đáp ứng mọi tiêu chí G-PDF. Trạng thái G-PDF vẫn BLOCKED cho đến khi owner xem xét và Task 18.

## 4. Tương thích trình duyệt (CHỈ giả lập desktop, không phải điện thoại)

Playwright trên một PC Windows: Chromium (HeadlessChrome 158) và WebKit (Playwright build, UA Safari 27.2). Nhãn bắt buộc: **desktop emulation, not a phone**. Không tính cho G-MOBILE.

| Hạng mục (desktop emulation, not a phone) | Chromium 158 | WebKit 27.2 |
|---|---|---|
| EXIF orientation 1..8 | 8/8 đúng (400x240, tâm mực góc trên-trái 0,23/0,12) | 8/8 đúng |
| PNG trong suốt -> nền trắng | pixel (0,0) = 255,255,255,255 | giống |
| `huge-6000x4000` | -> 2600x1733 (4,5 Mpx) | giống |
| Probe lỗi: `corrupt.jpg`, `fake.heic`, `fake.heif` | báo lỗi decode, bộ đếm 0 | giống |
| 48 MP `huge-8000x6000` x3 | hạ về 2600x1950, 0,40-0,59 s/lần, JPEG 36 KB | 0,49 s/lần, 36 KB |
| 108 MP `huge-12000x9000` x3 | hạ về 2600x1950, 0,59-0,63 s/lần | 0,92-1,06 s/lần |
| Bộ đếm sau mỗi lần | objectUrls 0, canvases 0 | objectUrls 0, canvases 0 |

Cả hai engine tự áp EXIF orientation khi `drawImage` từ `<img>`. Không crash, treo hay page error. Giới hạn: probe lỗi chỉ phủ lỗi decode; nhánh `drawImage`/`toBlob` ném lỗi mới được xác minh bằng đọc code. Ảnh 48/108 MP là ảnh phẳng tổng hợp, tệp nhỏ nhưng decode ra bitmap đầy đủ; điện thoại ít RAM có thể khác.

## 5. Ma trận thiết bị

Lượt chạy máy thật đầu tiên: owner, 2026-11-13, iPhone 12 Pro Max, iOS 27, Safari, qua LAN HTTP tới spike `3ab7d52` (sau 2 sửa lỗi trang thử: `52209b9` tự điền URL receiver, `3ab7d52` cộng dồn ảnh qua mỗi lần chụp). Quy trình dành cho owner: `docs/superpowers/specs/2026-11-12-multi-page-contract-input-device-qa.md` (sao chép từ `DEVICE_QA.md` của spike; mã spike nằm trên nhánh `spike/multipage-pdf-feasibility`).

| Nền tảng | Trạng thái |
|---|---|
| Android Chrome (bắt buộc) | **UNVERIFIED — owner quyết định bỏ qua thử Android ở Phase 0** (2026-11-13). Chưa có tệp/bằng chứng nào từ Android. Theo D-5 (chưa được owner đổi), Android Chrome thật vẫn **bắt buộc trước bản phát hành sản xuất** (Task 22, G-MOBILE) |
| iOS Safari (bắt buộc) | **PASS theo xác nhận của owner** (2026-11-13: "đã thử hết"). Agent chỉ kiểm được bằng chứng bên dưới; các hạng mục còn lại (chọn nhiều ảnh từ thư viện, HEIC, ảnh 48/108 MP trên máy, nền↔trước, mất mạng) dựa trên lời owner, agent không có tệp/nhật ký. M5, M9, M10 cần giao diện thật nên phải được kiểm lại ở Task 22 |
| Samsung Internet (tùy chọn) | **UNVERIFIED** |
| iOS Chrome (tùy chọn) | **UNVERIFIED** |

**Bằng chứng iPhone 12 Pro Max / iOS 27 / Safari (owner, 2026-11-13), PDF kiểm bằng `frontend/tests/compat/backend_pdf_probe.py`:**

| Lượt | Đầu vào | PDF | Kết quả backend |
|---|---|---|---|
| 1 (11:30) | 5 ảnh dọc tỷ lệ màn hình (có thể là ảnh chụp màn hình, owner chưa xác nhận) | 1,21 MiB, 5 trang 1201×2600 | `validate_file` nhận; OCR cả file; trong ngân sách; cấu trúc OK |
| 2 (11:37) | **4 ảnh camera chụp liên tiếp** (`capture`, mỗi lần một ảnh, cộng dồn) — 3 dọc, 1 ngang | 3,60 MiB, 4 trang (3 × 975×1300 pt, 1 × 1300×975 pt) | nhận; OCR; trong ngân sách; cấu trúc OK; render đúng pixel. Ảnh thu nhỏ từng trang được xem bằng mắt: **cả 4 trang đứng đúng chiều (EXIF dọc và ngang)** |
| 3–5 (11:40, 3 lần liên tiếp) | cùng 5 ảnh | 3 PDF 2,07 MiB, 5 trang 1201×2600, **SHA-256 giống hệt nhau** (cùng đầu vào cho cùng đầu ra) | cả 3 nhận; OCR; trong ngân sách; cấu trúc OK; không có báo cáo tab bị tải lại |

Đã chứng minh một phần trên iOS Safari: M2 (chụp tuần tự, quay lại trang, ảnh được giữ), M3 (EXIF dọc/ngang, giải mã ảnh camera 12 MP và hạ về 1950×2600), M6 một phần (tạo PDF 3 lần liên tiếp, không thấy tab tải lại; owner báo bộ đếm LIVE `objectUrls`/`canvases` về 0 — chỉ chứng minh nhả tham chiếu; không đo bộ nhớ), M8 một phần (gửi thành công; chưa thử hủy/mất mạng/thử lại). **Chưa thử:** M1 xác nhận chọn nhiều ảnh từ thư viện, M4 HEIC/HEIF, ảnh 48/108 MP, M5 (giao diện thật chưa có — thuộc Phase 1), M7 nền↔trước khi đang tạo PDF, M9, M10. Ảnh thật của owner có thể chứa người/dữ liệu cá nhân: các bản sao tạm của agent đã xóa; bản trong thư mục `spike-pdf-*` của receiver cần owner xóa.

Owner cho biết mọi ảnh đều chụp bằng camera. Lưu ý: lượt 1 và 3–5 có tỷ lệ 1201×2600 (≈ 19,5:9, tỷ lệ màn hình), khác tỷ lệ 4:3 của ảnh camera ở lượt 2; có thể ảnh đã được cắt/chụp ở chế độ khác — chưa xác định, không ảnh hưởng kết quả backend.


## 6. Bộ nhớ và ảnh lớn

- **QUAN SÁT hành vi an toàn (giả lập desktop):** bộ đếm objectUrls/canvases về 0 sau mỗi lần; không crash; thời gian ở mục 4. Bộ đếm chỉ chứng minh đã nhả tham chiếu.
- **ĐO bằng công cụ (tùy chọn): không thực hiện.** Do đó **không có tuyên bố nào** về việc bộ nhớ được thu hồi.
- Ảnh 48/108 MP kiểm tra xử lý có giới hạn và lỗi nhẹ nhàng, không đảm bảo thành công trên máy ít RAM. Hành vi trên điện thoại thật chưa biết.

## 7. Độ nét cục bộ (Task 4, thông tin, không ngưỡng đạt/trượt)

Không chạy OCR/Gemini/mạng (D-4), không CER. Trang giả 3024x4032 (A4 5,08 px/pt, chữ thân 10 pt = em 51 px) -> 1950x2600 (5,07 Mpx, tỉ lệ 0,645) -> JPEG 0,85 (~0,70 MB) -> PDF 1 trang -> render 2x của backend.

| Biến thể | Chiều cao chữ hoa (H) 10 pt: nguồn -> sau render | Em 10 pt sau render |
|---|---|---|
| clean | 34 px -> **22 px** | 33 px |
| degraded (xoay 1,2 độ, mờ 1,6 px, nhiễu sigma 6) | 38 px -> **24 px** (mờ làm mực rộng ra) | 33 px |

Tệp crop trong `frontend/spike/legibility/` của nhánh spike (không sao chép sang nhánh tính năng): `clean-rendered-1200x400.png`, `degraded-rendered-1200x400.png`, `clean-original-over-rendered.png`, `degraded-original-over-rendered.png`. Lưu ý: nửa "original" của hai ảnh so sánh đã được **resize về tỉ lệ rendered**, không phải điểm ảnh gốc. Chỉ đo chiều cao mực dòng "HEHEH" (ngưỡng < 128); chưa đo x-height và dấu thanh riêng. Phông Times New Roman sạch, không phải chữ in/viết tay thật, nên không nói gì về độ chính xác OCR. Tác giả nhìn thoáng thấy dấu thanh vẫn tách rời, nhưng **owner chưa kiểm tra bằng mắt (PENDING)** và **chưa chạy OCR**.

## 8. Đề xuất giá trị `limits` cho Phase 1 (để owner duyệt)

Đề xuất **giữ** mặc định: cạnh dài tối đa **2600 px**, diện tích <= **5,5 Mpx**, JPEG **0,85**, cảnh báo ảnh thấp phân giải khi cạnh dài < **1200 px**.

Lý do từ số liệu:
- 2600 px / 5,5 Mpx cho PDF render 1:1 qua backend (scale 2, pt = px/2), nằm trong ngưỡng 6.000.000 px/trang với biên an toàn (2600x2600 = 6,76 Mpx bị từ chối; 2500x2200 = 5,5 Mpx được chấp nhận).
- JPEG 0,85 giữ 5 trang hợp lệ trong 20 MiB ngay cả với ảnh nhiễu khó nén (13,68 đến 13,93 MiB đo ở 2600x1950; ngoại suy khoảng 15,1 MiB ở ngưỡng 5,5 Mpx), còn dư khoảng 25 phần trăm so với 20 MiB; mới đo bộ mã hóa JPEG desktop.
- Độ nét: chữ 10 pt cho chữ hoa cao 22-24 px sau render, em 33 px, trên trang A4 mô phỏng.
- Cảnh báo < 1200 px: chưa có bằng chứng nào để đổi, giữ làm mặc định; ngưỡng này chưa được thử với OCR.

Còn phải xác nhận trên thiết bị: ảnh camera thật trên máy yếu (có crash khi decode không), kích thước/độ nén thực của ảnh camera, và kết quả kiểm bằng mắt của owner. Đây là **đề xuất, chưa phải quyết định đã duyệt**.

## 9. Quyết định dự phòng (a)-(d)

Chưa nhánh dự phòng nào được kích hoạt, vì chưa có dữ liệu thiết bị.

| | Câu hỏi | Bằng chứng giả lập desktop | Trạng thái |
|---|---|---|---|
| (a) | EXIF có tự áp dụng đúng trên Android Chrome và iOS Safari? Nếu không, thêm đọc EXIF orientation trước Phase 1 | Chromium và WebKit desktop: 8/8 | **PENDING** chạy máy thật |
| (b) | 48/108 MP có làm crash tab ở nền tảng nào? Nếu có, thêm kiểm kích thước từ header JPEG/PNG (`MAX_SOURCE_PIXELS`) | Desktop: hạ cỡ thành công, không crash | **PENDING** |
| (c) | Tần suất tab bị hủy khi mở camera trên Android; cần thông báo "hãy chọn lại ảnh"? | Không giả lập được | **PENDING** (DEVICE_QA bước 7, 9) |
| (d) | Mỗi nền tảng trả HEIC/HEIF và `type` rỗng ra sao? | Desktop: `fake.heic/heif` và `corrupt.jpg` báo lỗi decode rõ ràng, bộ đếm 0 | **PENDING** (DEVICE_QA bước 8) |

**Hệ quả của việc (a) và (b) còn PENDING:** kế hoạch (Task 5, 6) yêu cầu chốt (a) và (b) tại Phase 0, trước Phase 1, nhưng chưa có lượt chạy máy thật nào; kiểm tra độ nét bằng mắt của owner cũng còn PENDING. Duyệt Phase 1 ngay bây giờ nghĩa là xây bộ rasterizer (Task 11) trên một giả định chưa được kiểm chứng. Do đó cần MỘT trong hai: (1) owner chạy spike trên Android Chrome và iOS Safari trước (`device-qa.md`), hoặc (2) owner ghi một **văn bản miễn trừ** giới hạn Phase 1 ở các task không phụ thuộc việc decode ảnh (Task 7-10, 14, 15), còn Task 11-13 và các task sau chờ kết quả thiết bị.

Nếu (a) hoặc (b) xảy ra trên máy thật, kế hoạch hiện chưa gán task cho nhánh dự phòng (cố ý): cần dừng và xin bản sửa kế hoạch riêng (thêm `MAX_SOURCE_PIXELS` + đọc kích thước header, hoặc đọc EXIF) trước Phase 1. Phương án chỉnh hướng ảnh hiện tại: dựa vào việc trình duyệt tự áp EXIF khi vẽ `<img>` lên canvas, chưa có mã đọc EXIF riêng.

## 10. Bảng cổng (trạng thái thật)

| Cổng | Bằng chứng | Trạng thái |
|---|---|---|
| G-PDF | Spike đáp ứng mọi tiêu chí (mục 3); chưa thử > 20 MiB | **BLOCKED** chờ owner xem xét và Task 18 |
| G-DEP | Đáp ứng tiêu chí (mục 2); rủi ro bảo trì ghi nhận | **BLOCKED** chờ owner duyệt và xác nhận trên thiết bị |
| G-MOBILE | Android Chrome và iOS Safari đều UNVERIFIED | **BLOCKED** |
| G-PRIV | Chưa có bản copy/URL được duyệt | **BLOCKED** |
| G-REGRESSION | Thuộc Phase 2 | **BLOCKED** |

## 11. Phát hiện nhỏ còn tồn đọng (từ sổ theo dõi)

- `receiver.mjs`: đã có giới hạn 50 MiB/body, `req.on('error')`, tên tệp ngẫu nhiên, handler `error` của server, và phản hồi chỉ trả tên tệp (không trả đường dẫn tuyệt đối). Còn lại: lắng nghe `0.0.0.0`, không xác thực, CORS `*`, số request không giới hạn (có thể đầy đĩa), PDF nhận được ở lại trong `%TEMP%/spike-pdf-*` đến khi xóa thủ công; `vite --host` cũng mở dev server ra LAN. Giảm thiểu bằng ghi chú an toàn ở mục 1 của device-qa (Wi-Fi riêng tin cậy, chỉ chụp trang in giả, tắt cả hai server ngay sau phiên, xóa thư mục `spike-pdf-*`).
- `exif-check.js`: đường dẫn tuyệt đối và cổng cứng; kiểm tra EXIF dựa vào góc phần tư, không so văn bản.
- Probe lỗi chỉ phủ decode; nhánh `drawImage`/`toBlob` ném lỗi chỉ xác minh bằng đọc code.
- PDF đối chứng chỉ vi phạm kiểm tra metadata.
- `large-image-check.js` chỉ báo cáo, không assert (hạ cỡ, bộ đếm).
- `legibility.py`: đường dẫn phông Windows cứng; dòng trên cùng của crop bị cắt; chỉ một biến thể trang.
- Worst-case 5x12 MP chạy bằng số liệu và lệnh ghi lại, probe chạy mỗi PDF một thư mục.
- `PHASE0_NOTES.md` gốc có ký tự "±" bị mã hóa sai và ghi "owner đã chấp nhận" rủi ro bảo trì; cả hai đã sửa trong báo cáo này.

**Ghi chú cho Phase 1:**

- Task 11 nên thêm fixture JPEG thật bị cắt cụt (`corrupt.jpg` hiện là byte ngẫu nhiên) và lưu ý `fake.heic`/`fake.heif` không phải HEIC thật.
- Spike dùng `accept="image/*"` cho ô chọn ảnh; Phase 1 phải ghi rõ dùng `accept` nào vì phát hiện (d) về HEIC/HEIF phụ thuộc vào giá trị này.
- Giữ nhánh spike cho đến khi owner xem các crop độ nét (mục 7).

## 12. Phát hiện riêng cho owner và câu hỏi mở

**Cổng trước Phase 1:** (a), (b) và kiểm tra độ nét bằng mắt đều PENDING (mục 9). Duyệt Phase 1 bây giờ nghĩa là xây rasterizer (Task 11) trên giả định chưa kiểm chứng. Owner cần chọn: chạy spike Android Chrome + iOS Safari trước, HOẶC ghi văn bản miễn trừ giới hạn Phase 1 ở Task 7-10, 14, 15 (không phụ thuộc decode ảnh), với Task 11-13 và các task sau chờ kết quả thiết bị.

1. **10 advisory moderate `npm audit` có sẵn** trong chuỗi eslint/typescript-eslint/minimatch (không do pdf-lib). Có muốn xử lý toolchain trước Phase 1 không?
2. Chấp nhận pdf-lib không còn bảo trì (đang pin 1.17.1) hay yêu cầu phương án thay thế/kế hoạch rút lui?
3. Duyệt `limits` đề xuất (2600 px / 5,5 Mpx / JPEG 0,85 / cảnh báo 1200 px)?
4. Ai chạy ma trận thiết bị (Android Chrome, iOS Safari bắt buộc) và khi nào? Có kiểm tra bằng mắt các crop độ nét (mục 7) không?
5. Nếu thiết bị cho thấy (a) hoặc (b), cần một bản sửa kế hoạch riêng trước Phase 1.
6. Giữ hay xóa nhánh spike sau khi owner duyệt (không merge).
7. Chính sách G-PRIV (bản copy/URL được duyệt) chưa có.
