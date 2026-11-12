# Kế hoạch triển khai: nhập nhiều trang ảnh hợp đồng → một PDF (SafeNest AI)

> **Dành cho agent thực thi:** BẮT BUỘC dùng `superpowers:subagent-driven-development` (khuyến nghị) hoặc `superpowers:executing-plans` để làm từng task. Các bước dùng checkbox `- [ ]`. **Không bắt đầu thực thi khi owner chưa duyệt kế hoạch này.**

**Mục tiêu:** cho phép chọn nhiều ảnh từ thư viện hoặc chụp nhiều trang liên tiếp, xem trước/thêm/xóa/đổi thứ tự, ghép thành **một** PDF trên máy và gửi qua `POST /contracts` hiện có, ra một hợp đồng và một review AI.

**Kiến trúc:** logic thuần (`.ts`, chạy được bằng `node --test`) tách khỏi React. Một reducer quản lý danh sách trang; một `Rasterizer` (canvas) chuẩn hóa từng ảnh thành JPEG đúng chiều và đúng cỡ; `buildContractPdf` nạp động `pdf-lib` để ghép PDF; `resolveUploadFile` quyết định tệp gửi (đường cũ trả đúng đối tượng `File` gốc). `ContractReviewFlow` điều phối thêm trạng thái "đang tạo PDF"; `useLiveReview` và `reviewApi` **không đổi**.

**Công nghệ:** React 19, TypeScript (`erasableSyntaxOnly`), Vite 8, `node:test` với `--experimental-strip-types`, `playwright-cli` (kiểm tra trình duyệt, mock mọi request), `pdf-lib@1.17.1` (ghim chính xác, `import()` động), backend `.venv` chỉ để chạy probe đọc-chỉ.

**Spec:** `docs/superpowers/specs/2026-11-12-multi-page-contract-input-design.md` (commit `bf29830`). Đọc cùng file này. Spec là bản thiết kế, **không chứng minh tính khả thi**: Phase 0 phải chứng minh.

## Ràng buộc chung (sao chép nguyên văn từ spec và quyết định của owner)

- Chỉ frontend. **Không** sửa backend, API, DB, pipeline AI; không tạo migration.
- Luồng nhiều ảnh: **tối đa 5 trang ảnh** (`MAX_PAGES = 5`). Không nâng nếu chưa có quyết định riêng.
- PDF sinh ra **≤ 20 MiB** (`MAX_PDF_BYTES = 20 * 1024 * 1024`), gửi qua `POST /contracts` hiện có: một trường `file`, `application/pdf`.
- Giữ nguyên hành vi upload PDF đơn và ảnh đơn: đối tượng `File` gốc, byte, tên, `Content-Type` không đổi.
- `pdf-lib@1.17.1` ghim **chính xác** (không `^`), nạp bằng `import()` động, chỉ sau khi qua cổng `G-DEP`.
- Giả thuyết Phase 0 (không phải cấu hình cuối): cạnh dài **2600 px**, JPEG **0,85**, cảnh báo dưới **1200 px**, trần diện tích **5 500 000 px**; trang PDF (pt) = pixel ÷ 2.
- Backend thật: render ×2 bằng PyMuPDF; mỗi trang `(w·2)·(h·2) ≤ 6 000 000`; ≤ 5 trang; PDF ảnh-only đi đường OCR cả file.
- **Không** benchmark CER, không bộ dữ liệu ground-truth, không thử nghiệm Gemini quy mô lớn (quyết định mới nhất của owner). Chỉ có **OCR smoke test nhẹ, dữ liệu tổng hợp, ≤ 6 lần gọi**, và chỉ khi owner cho phép.
- Giữ ngữ nghĩa retry hiện có; **không bao giờ** tuyên bố "tải lên đúng một lần" sau một lỗi mạng mơ hồ (upload không có `Idempotency-Key`).
- **Không bịa** cam kết riêng tư, chính sách đồng ý hay URL. Nội dung thông báo và URL chỉ dùng bản **owner cung cấp và đã duyệt** (`G-PRIV`).
- Không lưu ảnh/PDF vào `localStorage`/`sessionStorage`/IndexedDB/Cache API; không log tên tệp hay nội dung; thu hồi mọi object URL; giải phóng canvas ngay.
- Không cài dependency, không push, không merge, không deploy khi chưa được duyệt từng bước (xem mục "Cổng và người duyệt"). Tuân thủ `AGENTS.md` (gốc và `frontend/AGENTS.md`): không đọc/in `.env` thật.

## Review Focus (các tình huống dễ làm hỏng, spec không nêu hết; mỗi dòng có test ở task chủ)

1. **Ảnh chụp dọc có EXIF orientation 6/8** phải đứng đúng chiều trong PDF (Task 11, 18, 19).
2. **PNG có nền trong suốt** (ảnh chụp màn hình): nền phải **trắng**, không đen sau khi sang JPEG (Task 11, 19).
3. **Ảnh rất lớn (6000×4000, 48 MP) hoặc không giải mã được**: lỗi theo từng trang, giao diện không treo, danh sách giữ nguyên (Task 11, 16, 19).
4. **Sửa danh sách trang hoặc bấm bắt đầu hai lần khi đang tạo PDF**: không gửi PDF cũ, không tạo hai lần (Task 13, 17, 19).
5. **Chọn vượt chỗ còn lại, có tệp trùng nội dung hoặc trùng tên/kích thước**: không loại âm thầm, liệt kê tên tệp chưa thêm, trùng chỉ gắn cờ (Task 9, 10, 19).
6. Phụ: `crypto.subtle` không có trên HTTP thường (kiểm thử LAN) → không gắn cờ trùng, không lỗi (Task 10); camera bị hủy (không có tệp) → không đổi trạng thái (Task 16, 19).

## Sổ quyết định

**Đã được duyệt:** hướng A (ghép PDF ở frontend); Q1 (5 trang, không đổi backend); Q2 (giả thuyết 2600/0,85/1200 chờ Phase 0); Q3 (thông báo + ô xác nhận không tích sẵn, chỉ dùng văn bản đã duyệt); Q4 (`pdf-lib@1.17.1` có điều kiện); **CER bị loại khỏi MVP**.

**Chưa giải quyết (không được tự quyết; cần owner trả lời trước task nêu):**

| ID | Câu hỏi | Cần trước | Đề xuất mặc định (nếu owner không đổi) |
|---|---|---|---|
| D-1 | Nút "Chụp ảnh" cũ (một ảnh) có chuyển thành lối vào chế độ nhiều trang không? Một trang thì vẫn gửi **tệp ảnh gốc nguyên vẹn** | Task 17 | Có |
| D-2 | Ô xác nhận dữ liệu áp dụng cho **mọi** upload hay chỉ chế độ nhiều trang (spec 13.3 đề xuất mọi upload; đổi giao diện đường cũ, không đổi byte) | Task 14, 17 | Mọi upload |
| D-3 | Khi chọn vượt chỗ: thêm phần vừa đủ + liệt kê tên tệp chưa thêm (spec 5.D) | Task 9 | Như spec |
| D-4 | Cho phép OCR smoke test (≤ 6 lần gọi thật, dữ liệu tổng hợp, ai cấp khóa/chạy) | Task 4 | Hỏi lại; nếu không cho phép → bỏ, ghi rõ |
| D-5 | Mẫu iPhone/iOS, có Mac để dùng Web Inspector không | Task 5, 22 | Ghi vào báo cáo |

## Cổng và người duyệt (tất cả đang **BLOCKED** tại thời điểm viết kế hoạch)

| Cổng | Nội dung phải chứng minh | Bằng chứng | Người duyệt | Trạng thái |
|---|---|---|---|---|
| **G-PDF** | PDF do `pdf-lib` tạo được backend chấp nhận: `validate_file`, trần pixel biên 5,5/6,0 Mpx, `render_pages` ra đúng pixel ảnh, đi đường OCR, ≤ 5 trang | Task 2 (spike) và Task 18 (module thật); đầu ra probe lưu trong báo cáo Phase 0 | Owner, sau review độc lập | **BLOCKED** |
| **G-MEM** | Trên **iPhone Safari thật**: camera/`capture`/`multiple`, EXIF 1–8, bộ nhớ khi tạo PDF 5 trang (kể cả ảnh lớn), dọn dẹp, danh tính retry | Task 5 (spike) và Task 22; ghi mẫu máy, iOS, kết quả từng bước | **Chỉ owner** (cần thiết bị thật) | **BLOCKED** |
| **G-PRIV** | Thông báo xử lý dữ liệu **đã duyệt** và URL chính sách **hợp lệ** do owner cung cấp; ô xác nhận không tích sẵn | Task 14 (khung + test bất biến); nội dung và URL do owner giao | **Owner** (và bên pháp lý/vận hành nếu owner yêu cầu: `DATA_RETENTION.md` v1.1 tự ghi "cần rà soát") | **BLOCKED** (không có văn bản đã duyệt trong repo) |
| **G-REGRESSION** | Luồng PDF đơn/ảnh đơn và review hiện có không đổi: byte upload, tên, `Content-Type`, không request thừa; toàn bộ test hiện có đạt | Task 20, 21; đối chứng với `f833501` | Owner, sau review độc lập | **BLOCKED** |
| G-DEP *(phụ)* | `pdf-lib@1.17.1`: `npm audit` = 0, lockfile chỉ có gói dự kiến, chunk động tách khỏi chunk đầu, chạy được trên Safari | Task 1; Task 7 | Owner (phê duyệt cài đặt, `frontend/AGENTS.md`) | **BLOCKED** |
| G-OCR *(phụ, thông tin)* | OCR smoke test đọc được các token mẫu có dấu ở cấu hình mặc định (không có CER) | Task 4, nếu D-4 cho phép | Owner | **BLOCKED / có thể bỏ theo D-4** |

Quy tắc: một cổng chỉ chuyển sang PASSED khi có bằng chứng trong báo cáo Phase 0 hoặc PR **và** người duyệt ghi nhận. Agent không tự chuyển cổng. Không merge Draft PR khi còn cổng **BLOCKED**.

## Cấu trúc file

Tạo mới (mọi logic thuần là `.ts`, không import CSS/JSX để `node --test` chạy được):

| File | Trách nhiệm |
|---|---|
| `frontend/src/features/contract-review/pages/limits.ts` | Hằng số, `fitWithin`, `pagePoints`, `withinBackendBudget`, `isLowResolution` |
| `…/pages/types.ts` | Kiểu `ContractPage`, `PageProblem`, `PageWarning`, `NotAddedFile`, `MultiPageControls` |
| `…/pages/pagesState.ts` | `PagesState`, `pagesReducer`, `planAddition`, `pagesSignature` |
| `…/pages/contentHash.ts` | `sha256Hex`, `flagDuplicates` |
| `…/pages/preparedCache.ts` | Bộ nhớ một ô giữ `File` PDF theo chữ ký danh sách trang |
| `…/pages/rasterizer.ts` | `Rasterizer`, `createCanvasRasterizer`, `normalizePage`, `PageProcessingError` |
| `…/pages/buildContractPdf.ts` | `buildContractPdf`, `PdfBuildError` (nạp động `pdf-lib`) |
| `…/pages/resolveUploadFile.ts` | `UploadSource`, `resolveUploadFile` |
| `…/pages/startGate.ts` | `startGate` (khi nào được bấm bắt đầu) |
| `…/pages/dataNotice.ts`, `DataNotice.tsx` | Nội dung thông báo (cổng G-PRIV) và ô xác nhận |
| `…/pages/pageMessages.ts` | Mọi thông điệp tiếng Việt: lỗi trang, lỗi PDF, hủy, nhắc về upload mơ hồ |
| `…/pages/useContractPages.ts`, `PageList.tsx`, `pages.css` | Hook React, danh sách trang, kiểu dáng |
| `frontend/tests/lib/{page-limits,pages-state,content-hash,rasterizer,build-contract-pdf,resolve-upload-file,start-gate,data-notice,page-messages}.test.ts` | Unit test |
| `frontend/tests/fixtures/pages/*` + `make_page_fixtures.py` | Ảnh tổng hợp (EXIF 1–8, PNG trong suốt, 6000×4000, hỏng, HEIC giả) |
| `frontend/tests/compat/emit-sample-pdfs.test.ts`, `backend_pdf_probe.py` | Tương thích backend (G-PDF) |
| `frontend/tests/browser/{multi-page-input,legacy-upload}.check.js` | Kiểm tra trình duyệt |
| `docs/superpowers/specs/2026-11-12-multi-page-contract-input-phase0-findings.md` | Báo cáo Phase 0 (kết quả, giá trị `limits` cuối, trạng thái cổng) |

Sửa: `ContractReview.tsx`, `ContractReviewFlow.tsx`, `contract-review.css` (chỉ khi cần), `frontend/package.json` + `package-lock.json` (Task 7). **Không** sửa: `useLiveReview.ts`, `reviewApi.ts`, `backend/**`, `docs/api/**`.

## Thứ tự phụ thuộc

```
Phase 0:  1 ─► 2 ─► 6
          1 ─► 3 ─► 5 ─► 6        (4 song song sau 2, tùy D-4)
                                   6 = cổng chuyển sang Phase 1 (owner duyệt)
Phase 1:  7 ─► 8 ─► 9 ─► 10
               8 ─► 11 ─► 12 ─► 13
               14, 15 độc lập (sau 8)
               9,10,13,14,15 ─► 16 ─► 17
Phase 2:  12 ─► 18 ;  17 ─► 19, 20 ─► 21 ─► 22 (owner) ─► 23 ─► 24
```

Nhánh: Phase 0 làm trên nhánh vứt bỏ `spike/multipage-pdf-feasibility` (tạo từ `feat/mobile-multi-page-contract-input`); **chỉ sao chép** fixtures, script probe và báo cáo về nhánh tính năng, không merge nhánh spike. Phase 1–2 làm trên `feat/mobile-multi-page-contract-input`.

Lệnh dùng chung (chạy từ `frontend/`): unit `node --test --experimental-strip-types tests/lib/<file>.test.ts`; toàn bộ `node --test --experimental-strip-types "tests/**/*.test.ts"`; kiểm tra tĩnh `npm run lint`, `npx tsc -b`, `npm run build`; trình duyệt `playwright-cli run-code --filename=tests/browser/<name>.check.js` với dev server `VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort`. Probe backend: `PYTHON_DOTENV_DISABLED=1 <backend .venv python> -I …` chạy từ thư mục `backend` của worktree, không đọc `.env`.

---

# PHASE 0 — Khả thi kỹ thuật (spike, không merge)

### Task 1: Cài `pdf-lib` trên nhánh spike và đo phụ thuộc (G-DEP)

**Cần trước:** owner đã duyệt kế hoạch này và cho phép cài trên nhánh spike. **Phạm vi:** chỉ nhánh `spike/multipage-pdf-feasibility`.
**Files:** sửa `frontend/package.json`, `frontend/package-lock.json` (chỉ trên spike); tạo `frontend/spike/measure-bundle.mjs`.

- [ ] **Bước 1:** `git switch -c spike/multipage-pdf-feasibility feat/mobile-multi-page-contract-input`; ghi lại kích thước chunk của `npm run build` **trước khi cài** (tên chunk + gzip) làm đối chứng.
- [ ] **Bước 2:** `npm install --save-exact pdf-lib@1.17.1`. Kỳ vọng: `package.json` ghi `"pdf-lib": "1.17.1"` (không `^`).
- [ ] **Bước 3:** kiểm tra: `npm audit` (0 lỗ hổng), `npm ls pdf-lib pako @pdf-lib/upng @pdf-lib/standard-fonts tslib` và `git diff package-lock.json` chỉ thêm các gói đó; `npm ls --all --long` ghi giấy phép (MIT).
- [ ] **Bước 4:** tạo một module thử `frontend/spike/pdfLoader.ts` với `await import('pdf-lib')`; `npm run build`; ghi: chunk đầu **không đổi**, chunk động của `pdf-lib` tách riêng (tên, KB, gzip).
- [ ] **Bước 5 (kết quả):** ghi bảng số liệu vào bản nháp báo cáo Phase 0 (Task 6). Không commit lên nhánh tính năng.
**Chấp nhận:** audit = 0; lockfile chỉ gói dự kiến; chunk động tách; số liệu đủ để so sánh ở Task 21. **Rủi ro:** chuỗi cung ứng (ghim chính xác + lockfile), kích thước bundle.

### Task 2: PDF do `pdf-lib` tạo so với backend thật (G-PDF, phần spike)

**Cần trước:** Task 1. **Files:** tạo `frontend/spike/make-pdfs.mjs`, `frontend/spike/backend_pdf_probe.py` (bắt đầu từ probe có sẵn ngoài repo `…/tmp/pdfbudget_probe.py`).

- [ ] **Bước 1 (probe viết trước):** mở rộng probe để đọc thư mục `PDF_COMPAT_IN` và với **mỗi** PDF in ra: `validate_file`, định tuyến (`DigitalPdfExtractor.extract` → embedded hay OCR), kết quả `render_pages` (kích thước từng trang) hoặc `document_exceeds_review_limits`, số trang, `/Producer`/`/Creator`/`/Title`/`/Author`/`/CreationDate` có hay không, và có `/Encrypt`, `/JavaScript`, `/AcroForm`, `/EmbeddedFile`, `/Rotate` hay không. Chạy với một PDF PyMuPDF để xác nhận probe đúng.
- [ ] **Bước 2:** `make-pdfs.mjs` tạo bằng `pdf-lib` (`PDFDocument.create({ updateMetadata: false })`, `embedJpg`, `drawImage`) các ca: 2600×1950 (trang 1300×975), 1950×2600, 2500×2200 (đúng 5,5 Mpx), 2600×2600 (phải bị từ chối), 3000×4000 pt=px (phải bị từ chối), 5 trang, 6 trang (phải bị từ chối), 1 trang. Ảnh JPEG lấy từ `tests/fixtures/pages` (Task 3) hoặc sinh bằng PIL.
- [ ] **Bước 3:** chạy probe trên thư mục đầu ra. **Tiêu chí:** `rect` trang = px/2; render = px ±1; chấp nhận ≤ 5,5 Mpx và từ chối ≥ 6,0 Mpx đúng biên (`(w·2)(h·2) ≤ 6 000 000` **bao gồm** biên); PDF ảnh-only đi đường OCR; `validate_file` (pypdf strict) chấp nhận; không có đối tượng cấm; metadata không chứa chuỗi riêng của `pdf-lib`.
- [ ] **Bước 4:** nếu **bất kỳ** tiêu chí trượt (đặc biệt strict pypdf từ chối): ghi nguyên văn lỗi, **dừng** và báo owner; không tự chuyển sang thư viện khác.
**Chấp nhận:** bảng kết quả đầy đủ trong báo cáo; G-PDF (phần spike) ghi PASS/FAIL có bằng chứng. **Rủi ro:** PDF hợp lệ với PyMuPDF nhưng bị pypdf strict từ chối.

### Task 3: Fixtures tổng hợp và kiểm tra EXIF trên Chromium

**Cần trước:** Task 1 (cho trang spike). **Files:** tạo `frontend/tests/fixtures/make_page_fixtures.py`, `frontend/tests/fixtures/pages/*`, `frontend/spike/feasibility.html` + `feasibility.ts`.

- [ ] **Bước 1:** `make_page_fixtures.py` (chạy bằng `.venv` backend, dùng Pillow) sinh dữ liệu **tổng hợp** (không dùng hợp đồng thật): `orientation-1.jpg … orientation-8.jpg` (ảnh có chữ "TOP-LEFT" ở góc trên-trái trước khi áp EXIF, gắn thẻ EXIF orientation 1–8), `transparent.png` (nền alpha 0, vẽ chữ đen), `huge-6000x4000.jpg` (gradient dễ nén), `tiny-300x200.jpg`, `corrupt.jpg` (byte rác có đuôi .jpg), `fake.heic` (byte rác `.heic`). Tổng dung lượng fixtures < 2 MB; ghi vào script cách tái tạo.
- [ ] **Bước 2:** `feasibility.ts`: nút "Chạy EXIF" nạp từng fixture bằng `<img>` + canvas (`drawImage`, nền trắng, JPEG 0,85), hiển thị kích thước đo được và ảnh kết quả; nút "Tạo PDF 5 trang" từ các ảnh người dùng chọn (dùng chuẩn hóa như spec, `pdf-lib`), gửi PDF tới receiver LAN `frontend/spike/receiver.mjs` (lưu vào thư mục tạm của hệ điều hành); bộ đếm công khai `window.__spike = { objectUrls, canvases }`.
- [ ] **Bước 3:** Playwright Chromium: với mỗi `orientation-N.jpg`, đọc pixel để xác nhận chữ "TOP-LEFT" nằm đúng vị trí sau chuẩn hóa (kể cả kích thước đo đã đổi chỗ rộng/cao với 5–8); `transparent.png` → pixel (0,0) là trắng; `huge-6000x4000.jpg` → đầu ra ≤ 2600 px cạnh dài và ≤ 5,5 Mpx.
- [ ] **Bước 4:** ghi kết quả Chromium vào báo cáo. Chromium **không** thay thế bằng chứng iPhone (Task 5).
**Chấp nhận:** 8/8 hướng đúng trên Chromium; nền trong suốt thành trắng; ảnh lớn bị hạ cỡ đúng. **Rủi ro:** `<img>` không áp EXIF trên một số bản Safari → quyết định phương án thay ở Task 6, **không** ở Task 11.

### Task 4: OCR smoke test nhẹ (G-OCR, tùy D-4)

**Cần trước:** Task 2 và D-4 được owner cho phép; **không** đọc/in `.env`; owner hoặc môi trường được duyệt cấp khóa. **Không CER, không ground truth, không so sánh nhiều cấu hình.**

- [ ] **Bước 1:** tạo 2 trang hợp đồng **giả** tiếng Việt (chữ có dấu dày, một số tiền, một ngày, một số điện thoại giả), PDF 2 trang bằng `pdf-lib` ở cấu hình mặc định (2600 px, 0,85).
- [ ] **Bước 2:** chạy qua đường OCR sẵn có của dự án đúng một lần cho mỗi trang (tối đa 6 lần gọi tổng cộng cho cả task), kiểm tra thủ công/bằng so sánh chuỗi rằng các token mẫu (vài từ có dấu, số tiền, ngày) **có mặt** trong kết quả.
- [ ] **Bước 3:** ghi: đạt/không đạt, số lần gọi, không lưu kết quả có dữ liệu thật. Nếu D-4 không cho phép: ghi "bỏ qua theo quyết định owner".
**Chấp nhận:** ghi nhận kết quả hoặc việc bỏ qua. Cổng này không chặn Phase 1.

### Task 5: Safari/iPhone thật (G-MEM, phần spike — do owner thực hiện)

**Cần trước:** Task 3; D-5. **Chỉ owner** có thiết bị. Agent chuẩn bị và ghi nhận kết quả.

- [ ] **Bước 1:** agent chạy `vite --host` + receiver LAN và gửi owner danh sách thao tác. Lưu ý: trang HTTP trên LAN **không có `crypto.subtle`** (ghi lại; sản phẩm thật chạy HTTPS).
- [ ] **Bước 2 (owner, trên iPhone):** ghi mẫu máy + phiên bản iOS; chạy "EXIF" với `orientation-1..8.jpg` (chép vào Ảnh) và **ảnh camera thật** dọc/ngang; chạy "PDF 5 trang" với 5 ảnh 12 MP từ thư viện, rồi 5 ảnh vừa chụp; lặp **3 lần liên tiếp**; thử `capture` (mỗi lần mở camera được một ảnh) và `multiple` (số ảnh chọn được); thử ảnh HEIC chọn với `accept="image/jpeg,image/png"` (tệp trả về là gì).
- [ ] **Bước 3:** đọc `window.__spike`: sau mỗi lần phải `objectUrls = 0`, `canvases = 0`. Quan sát: tab có tự tải lại/crash không. Nếu có Mac: Web Inspector → Memory (đỉnh và mức sau dọn). Nếu không có Mac: ghi rõ giới hạn (Safari không có `performance.memory`).
- [ ] **Bước 4:** PDF nhận ở receiver → chạy probe của Task 2 trên PDF thật từ iPhone.
**Chấp nhận (đề xuất cho owner):** không tải lại/crash; bộ đếm = 0; EXIF 8/8 đúng hoặc ghi rõ hướng nào sai; PDF thật từ iPhone qua probe. Mọi điều chưa đo được ghi là **chưa kiểm chứng**. G-MEM **không** thể PASS nếu thiếu bước này.

### Task 6: Báo cáo Phase 0 và cổng sang Phase 1

**Cần trước:** Task 1–3, 5 (và 4 nếu được phép). **Files:** tạo `docs/superpowers/specs/2026-11-12-multi-page-contract-input-phase0-findings.md` (trên nhánh tính năng; kèm fixtures và `backend_pdf_probe.py` sao chép từ spike).

- [ ] **Bước 1:** báo cáo gồm: số liệu Task 1; bảng probe Task 2; kết quả EXIF/nền trong suốt/ảnh lớn (Chromium + iPhone); bộ nhớ; OCR smoke (hoặc "bỏ qua"); **giá trị `limits` cuối cùng đề xuất** (giữ hay đổi 2600/0,85/1200/5,5 Mpx, có lý do từ số liệu); phương án chỉnh hướng ảnh được chọn; bảng cổng với trạng thái thật.
- [ ] **Bước 2:** commit chỉ tài liệu + fixtures + probe lên nhánh tính năng (`docs(phase0): …`). Xóa/giữ nhánh spike theo owner.
- [ ] **Bước 3:** **dừng và xin owner duyệt** chuyển sang Phase 1 (và duyệt `G-DEP`). Nếu G-PDF trượt hoặc EXIF không khả thi: dừng, báo, đề xuất hướng thay thế.
**Chấp nhận:** owner ghi nhận bằng văn bản các cổng PASSED/BLOCKED và giá trị `limits`. **Không bắt đầu Phase 1 nếu chưa có.**

---

# PHASE 1 — Triển khai tính năng (nhánh `feat/mobile-multi-page-contract-input`)

Quy ước mọi task Phase 1: viết **test trước**, chạy thấy FAIL, viết mã tối thiểu, chạy thấy PASS, `npm run lint`, rồi commit. Thông điệp commit dạng `feat(frontend): …` kèm dòng ghi công (Co-Authored-By/Claude-Session) theo chỉ dẫn phiên.

### Task 7: Thêm `pdf-lib@1.17.1` chính thức

**Cần trước:** Task 6 được duyệt (G-DEP). **Files:** `frontend/package.json`, `frontend/package-lock.json`.
- [ ] `npm install --save-exact pdf-lib@1.17.1` ; `npm audit`; `git diff` chỉ `package.json` + lockfile; `npm run build`.
- [ ] Commit `chore(frontend): add pdf-lib@1.17.1 (exact pin, dynamically imported)`.
**Chấp nhận:** như Task 1 Bước 2–4; chunk đầu không đổi so với đối chứng.

### Task 8: `limits.ts` (hằng số và phép tính kích thước)

**Files:** tạo `…/pages/limits.ts`, `tests/lib/page-limits.test.ts`. **Produces:**
```ts
export const MAX_PAGES = 5, MAX_PDF_BYTES = 20 * 1024 * 1024, MAX_LONG_EDGE_PX = 2600, MAX_PIXELS = 5_500_000,
  JPEG_QUALITY = 0.85, WARN_LONG_EDGE_PX = 1200, BACKEND_MAX_PAGE_PIXELS = 6_000_000, BACKEND_RENDER_SCALE = 2
export const IMAGE_TYPES: readonly string[]      // ['image/jpeg','image/png']
export interface Size { width: number; height: number }
export function fitWithin(size: Size): Size         // giữ tỷ lệ, không phóng to, cạnh dài ≤ MAX_LONG_EDGE_PX, diện tích ≤ MAX_PIXELS, số nguyên ≥ 1; ném RangeError nếu cạnh ≤ 0 hoặc không hữu hạn
export function pagePoints(size: Size): Size        // pixel ÷ 2
export function withinBackendBudget(points: Size): boolean   // (w·2)·(h·2) ≤ 6 000 000, bao gồm biên
export function isLowResolution(size: Size): boolean         // cạnh dài < WARN_LONG_EDGE_PX
```
(Nếu báo cáo Phase 0 đổi giá trị, dùng giá trị mới đã được owner duyệt.)
- [ ] **Test (FAIL trước):** `fitWithin({3000,4000}) → {1950,2600}`; `({4000,3000}) → {2600,1950}`; `({3000,3000})`: `w===h` và `w*h ≤ 5_500_000`; `({800,600})` không đổi; `({10000,100})` cạnh dài 2600 và cạnh ngắn ≥ 1; `({0,10})` và `({NaN,10})` ném `RangeError`; `pagePoints({1950,2600}) → {975,1300}`; `withinBackendBudget`: `({1300,1300})` false, `({1250,1100})` true, `({1500,1000})` true (biên 6 000 000), `({3000,4000})` false; **thuộc tính:** với mọi cỡ trong `[1×1, 800×600, 3000×4000, 6000×4000, 8000×6000, 10000×100, 100×10000]`, `withinBackendBudget(pagePoints(fitWithin(s))) === true`; `isLowResolution({1199,800}) true`, `({1200,800}) false`.
- [ ] Cài đặt; chạy PASS; commit `feat(frontend): page size limits`.
**Chấp nhận:** test xanh. **Rủi ro:** làm tròn vượt trần diện tích (dùng `Math.floor`).

### Task 9: `types.ts` và `pagesState.ts` (danh sách trang)

**Cần trước:** Task 8. **Files:** `…/pages/types.ts`, `…/pages/pagesState.ts`, `tests/lib/pages-state.test.ts`. **Produces:**
```ts
export type PageProblem = 'unsupported-type' | 'empty-file' | 'decode-failed'
export type PageWarning = { kind: 'low-resolution' } | { kind: 'possible-duplicate'; ofPageId: string }
export interface ContractPage { id: string; file: File; problem?: PageProblem; warnings: PageWarning[]; size?: Size }
export interface NotAddedFile { name: string }
export interface PagesState { pages: ContractPage[]; notAdded: NotAddedFile[] }
export type PagesAction =
  | { type: 'add'; pages: ContractPage[]; notAdded: NotAddedFile[] }
  | { type: 'patch'; id: string; patch: Partial<Pick<ContractPage, 'problem' | 'warnings' | 'size'>> }
  | { type: 'remove'; id: string } | { type: 'move'; id: string; direction: 'up' | 'down' }
  | { type: 'dismissNotAdded' } | { type: 'clear' }
export const emptyPages: PagesState
export function pagesReducer(state: PagesState, action: PagesAction): PagesState
export function planAddition(existing: number, files: readonly File[], newId: () => string): { pages: ContractPage[]; notAdded: NotAddedFile[] }
export function pagesSignature(pages: readonly ContractPage[]): string   // id theo thứ tự, nối bằng '|'
```
- [ ] **Test (FAIL trước):** `planAddition(3, 4 tệp)` → 2 trang + `notAdded` đúng **tên và thứ tự** 2 tệp cuối; tệp `image/heic` → trang có `problem:'unsupported-type'` và **vẫn tính vào chỗ**; tệp rỗng → `'empty-file'`; hai tệp cùng tên, cùng kích thước, cùng `lastModified` → **cả hai** được thêm (không loại theo tên/kích thước/ngày); reducer: `move` ở đầu/cuối là no-op, `remove`, `clear`; `add` vượt `MAX_PAGES` chuyển phần dư vào `notAdded` (không bao giờ có 6 trang); `pagesSignature` đổi khi đổi chỗ hoặc xóa; `dismissNotAdded` xóa danh sách; không đổi `state` đầu vào (bất biến).
- [ ] Cài đặt; PASS; commit `feat(frontend): contract page list state`.
**Chấp nhận:** test xanh; **mọi** tệp không vào danh sách đều xuất hiện trong `notAdded`. **Rủi ro:** mất trang âm thầm (D-3).

### Task 10: `contentHash.ts` và `preparedCache.ts`

**Cần trước:** Task 9. **Files:** `…/pages/contentHash.ts`, `…/pages/preparedCache.ts`, `tests/lib/content-hash.test.ts`. **Produces:**
```ts
export async function sha256Hex(blob: Blob): Promise<string | null>   // null nếu crypto.subtle không có hoặc lỗi
export function flagDuplicates(pages: readonly ContractPage[], hashes: ReadonlyMap<string, string>): ContractPage[]
export interface PreparedCache { get(signature: string): File | undefined; set(signature: string, file: File): void; clear(): void }
export function createPreparedCache(): PreparedCache
```
- [ ] **Test (FAIL trước):** `sha256Hex(new Blob(['abc']))` = `ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad`; với `crypto.subtle` bị che (undefined) trả `null` không ném; `flagDuplicates`: hai trang cùng hash → trang sau có `possible-duplicate` trỏ trang trước, **cả hai còn**; hash khác → không cờ; thiếu hash → không cờ; giữ nguyên cảnh báo `low-resolution` có sẵn; không bao giờ giảm số trang. Cache: `set(sig,f); get(sig) === f` (cùng đối tượng); chữ ký khác → `undefined`; `clear()`.
- [ ] Cài đặt; PASS; commit.
**Chấp nhận:** không xóa trang theo bất kỳ điều kiện nào. **Rủi ro:** giữ nguyên danh tính `File` cho retry.

### Task 11: `rasterizer.ts` (chuẩn hóa một ảnh)

**Cần trước:** Task 8. **Files:** `…/pages/rasterizer.ts`, `tests/lib/rasterizer.test.ts`. **Produces:**
```ts
export interface Rasterizer { measure(file: File): Promise<Size>; render(file: File, target: Size): Promise<Blob> }
export interface NormalizedPage { jpeg: Blob; size: Size }
export type PageProcessingCode = 'decode-failed' | 'encode-failed'
export class PageProcessingError extends Error { code: PageProcessingCode }   // gán trường tường minh (erasableSyntaxOnly)
export async function normalizePage(file: File, rasterizer: Rasterizer): Promise<NormalizedPage>  // measure → fitWithin → render
export function createCanvasRasterizer(quality?: number): Rasterizer   // <img> + canvas; nền trắng; áp EXIF; release canvas (width=0) và revoke URL trong finally
```
- [ ] **Test (FAIL trước, rasterizer giả):** `measure→{3000,4000}` ⇒ `render` được gọi với `{1950,2600}` và kết quả `size` = `{1950,2600}`; `measure` reject ⇒ `PageProcessingError('decode-failed')`; `measure` trả `{0,0}` ⇒ `decode-failed`; `render` reject hoặc trả Blob rỗng ⇒ `encode-failed`.
- [ ] Cài đặt; PASS. `createCanvasRasterizer` **không** test được trong Node: kiểm chứng ở Task 19 (EXIF 1–8, nền trắng, ảnh lớn, đếm canvas) và Task 5.
- [ ] Commit.
**Chấp nhận:** mọi nhánh lỗi có mã; `finally` luôn giải phóng. **Rủi ro:** rò canvas/URL trên Safari; nền trong suốt thành đen.

### Task 12: `buildContractPdf.ts`

**Cần trước:** Task 7, 8, 11. **Files:** `…/pages/buildContractPdf.ts`, `tests/lib/build-contract-pdf.test.ts`. **Produces:**
```ts
export type PdfBuildErrorCode = 'too-many-pages' | 'too-few-pages' | 'too-large' | 'aborted' | 'failed'
export class PdfBuildError extends Error { code: PdfBuildErrorCode }
export interface PdfBuildOptions { signal?: AbortSignal; onProgress?: (done: number, total: number) => void; today?: () => string; maxBytes?: number }
export async function buildContractPdf(pages: readonly NormalizedPage[], options?: PdfBuildOptions): Promise<File>
```
Tên tệp `hop-dong-YYYY-MM-DD-<N>-trang.pdf`, `type: 'application/pdf'`. `PDFDocument.create({ updateMetadata: false })`; mỗi trang `[pagePoints(size).width, pagePoints(size).height]`, `embedJpg`, `drawImage` phủ kín trang; không đặt tiêu đề/tác giả/ngày; nạp bằng `await import('pdf-lib')`; kiểm `signal` giữa các trang.
- [ ] **Test (FAIL trước, `pdf-lib` thật, JPEG nhỏ hợp lệ làm hằng số base64 trong test):** 2 trang `{1950,2600}` và `{2600,1950}` ⇒ `PDFDocument.load` cho `getPageCount()===2`, kích thước trang `975×1300` rồi `1300×975` **đúng thứ tự**; tên khớp `/^hop-dong-\d{4}-\d{2}-\d{2}-2-trang\.pdf$/` (với `today` cố định `'2026-11-12'`); byte thô không chứa `Hopding`, `/Title`, `/Author`, `/Encrypt`, `/JavaScript`, `/AcroForm`, `/EmbeddedFile`, `/Rotate`; 1 trang ⇒ `PdfBuildError('too-few-pages')`; 6 trang ⇒ `'too-many-pages'`; `signal` đã abort từ đầu ⇒ `'aborted'`; abort ngay trong `onProgress(1,2)` ⇒ `'aborted'` và không có `File` trả về; `maxBytes: 1000` ⇒ `'too-large'`; `onProgress` được gọi `(1,2)`, `(2,2)`.
- [ ] Cài đặt; PASS; commit.
**Chấp nhận:** test xanh; PDF phẳng. **Rủi ro:** metadata mặc định của `pdf-lib`; `save()` không hủy giữa chừng (kết quả bị bỏ nếu đã abort).

### Task 13: `resolveUploadFile.ts` (quyết định tệp gửi)

**Cần trước:** Task 9, 11, 12. **Files:** `…/pages/resolveUploadFile.ts`, `tests/lib/resolve-upload-file.test.ts`. **Produces:**
```ts
export type UploadSource = { kind: 'file'; file: File } | { kind: 'pages'; pages: readonly ContractPage[] }
export interface PrepareDeps { rasterizer: Rasterizer; signal?: AbortSignal; onProgress?: (done: number, total: number) => void }
export async function resolveUploadFile(source: UploadSource, deps: PrepareDeps): Promise<File>
```
- [ ] **Test (FAIL trước):** `kind:'file'` ⇒ kết quả `===` tệp đầu vào, rasterizer không được gọi; `pages` có 1 trang ⇒ `=== pages[0].file`, rasterizer không được gọi; 2 trang ⇒ PDF 2 trang, `render` gọi **tuần tự** (đếm đồng thời tối đa = 1) và theo thứ tự trang; abort sau trang 1 ⇒ `PdfBuildError('aborted')` và trang 2 **không** được render; trang có `problem` ⇒ ném `PageProcessingError('decode-failed')`; `onProgress` đúng `(1,2)`,`(2,2)`.
- [ ] Cài đặt; PASS; commit.
**Chấp nhận (một phần G-REGRESSION):** đường cũ trả đúng đối tượng. **Rủi ro:** retry phụ thuộc danh tính `File`.

### Task 14: Thông báo dữ liệu và ô xác nhận (G-PRIV: khung, không nội dung bịa)

**Cần trước:** Task 8; D-2. **Files:** `…/pages/dataNotice.ts`, `…/pages/DataNotice.tsx`, `tests/lib/data-notice.test.ts`. **Produces:**
```ts
export type NoticeStatus = 'pending-approval' | 'approved'
export interface DataNotice { status: NoticeStatus; intro: readonly string[]; pagesNote: string; acknowledgementLabel: string; policyUrl: string | null }
export const DATA_NOTICE: DataNotice
export function isNoticeReleasable(notice: DataNotice): boolean   // approved && intro.length>0 && policyUrl là https hợp lệ
// DataNotice.tsx: ({ mode: 'file' | 'pages'; checked: boolean; onChange(v: boolean): void; disabled: boolean }) => JSX
```
`DATA_NOTICE.status = 'pending-approval'`, `policyUrl = null`. Văn bản tạm **chỉ gồm điều kiểm chứng được từ mã**: "Ảnh của bạn được ghép thành một PDF ngay trên thiết bị này trước khi tải lên" (chỉ `pagesNote`); "Chưa có gì được tải lên cho tới khi bạn bấm Bắt đầu rà soát"; "Kết quả do AI hỗ trợ và có thể chưa chính xác". Nhãn xác nhận cũng là văn bản chờ duyệt. Khi `policyUrl` null: không hiển thị liên kết.
- [ ] **Test (FAIL trước):** `isNoticeReleasable` false khi `status:'pending-approval'`, hoặc `policyUrl` là `null`, `http://x`, `javascript:alert(1)`, chuỗi rỗng; true khi `approved` + `https://…` hợp lệ + `intro` không rỗng; **tripwire** văn bản tạm không khớp các mẫu `/mã hóa|bảo mật tuyệt đối|không (bao giờ )?chia sẻ|tuân thủ|GDPR|sẽ bị xóa|lưu trong \d/i` (chống tự bịa cam kết).
- [ ] Cài đặt; PASS. Component: `<label>` + `<input type="checkbox">` **không tích sẵn**, vùng bấm ≥ 44 px, không `role="alert"` khi chưa tích (lỗi "chưa xác nhận" thuộc Task 17).
- [ ] Commit. **Chấp nhận:** test xanh; **G-PRIV vẫn BLOCKED** cho tới khi owner giao văn bản và URL (thay `DATA_NOTICE` trong một commit riêng `docs/copy: approved data notice` chỉ chứa nội dung owner cung cấp).
**Rủi ro:** nội dung pháp lý; không liên kết tới `DATA_RETENTION.md` vì tài liệu đó chưa được duyệt hướng người dùng.

### Task 15: `pageMessages.ts` (thông điệp)

**Cần trước:** Task 9, 12. **Files:** `…/pages/pageMessages.ts`, `tests/lib/page-messages.test.ts`. **Produces:**
```ts
export const PAGE_PROBLEM_TEXT: Record<PageProblem, string>
export const PDF_BUILD_ERROR_TEXT: Record<Exclude<PdfBuildErrorCode, 'aborted'>, string>
export function notAddedText(names: readonly string[]): string       // nêu tên từng tệp chưa thêm và lý do "tối đa 5 trang"
export function moveAnnouncement(position: number, total: number): string   // "Trang đã chuyển lên vị trí 1 trên 3"
export const PREPARE_CANCELLED_TEXT: string      // "Đã dừng tạo PDF. Các trang vẫn được giữ."
export const UPLOAD_AMBIGUITY_NOTE: string       // gợi ý kiểm tra mục Hợp đồng trước khi thử lại; không tuyên bố đúng một lần
```
- [ ] **Test (FAIL trước):** mọi khóa của `PageProblem` và `PdfBuildErrorCode` (trừ `aborted`) có chuỗi không rỗng; `notAddedText(['a.jpg','b.jpg'])` chứa cả hai tên; **không** chuỗi nào khớp `/đúng một lần|chắc chắn|đảm bảo|không bao giờ trùng|an toàn tuyệt đối/i`; `UPLOAD_AMBIGUITY_NOTE` chứa "Hợp đồng" và "kiểm tra"; `moveAnnouncement(1,3)` chứa "1" và "3".
- [ ] Cài đặt; PASS; commit.
**Chấp nhận:** không có tuyên bố exactly-once. **Rủi ro:** diễn đạt sai về upload mơ hồ.

### Task 16: `useContractPages.ts`, `PageList.tsx`, `pages.css`

**Cần trước:** Task 9, 10, 11, 13, 15. **Files:** `…/pages/useContractPages.ts`, `…/pages/PageList.tsx`, `…/pages/pages.css`, thêm `MultiPageControls` vào `types.ts`.
**Produces:**
```ts
export interface MultiPageControls { pages: readonly ContractPage[]; notAdded: readonly NotAddedFile[]; thumbnails: ReadonlyMap<string, string>;
  onAddFiles(files: File[]): void; onRemove(id: string): void; onMove(id: string, direction: 'up' | 'down'): void; onDismissNotAdded(): void; onClear(): void }
export function useContractPages(): { controls: MultiPageControls; state: PagesState; cache: PreparedCache; signature: string }
```
- [ ] **Bước 1 (test trước):** thêm vào `tests/lib/pages-state.test.ts` các ca còn thiếu của hook thuần (không cần React): mọi thay đổi (`add`/`remove`/`move`/`clear`) làm `pagesSignature` đổi; sau thay đổi `cache.get(oldSignature)` không còn được dùng (Flow so sánh chữ ký). Phần React kiểm bằng Task 19.
- [ ] **Bước 2:** hook tạo thumbnail nhỏ (≈ 320 px, tuần tự, `Rasterizer.render` với `target` nhỏ) cho từng trang hợp lệ; gắn `size`, cờ `low-resolution` (`isLowResolution`), cờ trùng (Task 10); đặt `problem:'decode-failed'` khi `measure` lỗi; **thu hồi** URL khi xóa/clear/unmount; không ghi vào bất kỳ kho lưu trữ nào.
- [ ] **Bước 3:** `PageList.tsx`: mỗi dòng có thumbnail (`alt` rỗng, nhãn "Trang k"), cờ cảnh báo bằng chữ (không chỉ màu), nút lên/xuống/xóa ≥ 44 px có `aria-label` ("Chuyển trang 2 lên trước"…), nút "Xem lớn" mở ảnh hiện tại trong tab như `previewFile` cũ; vùng `role="status"` luôn có mặt công bố `moveAnnouncement`; thông báo `notAdded` là `role="alert"`, **không tự biến mất**, có nút "Đã hiểu"; sau khi xóa, focus chuyển sang dòng kế (hoặc nút thêm khi hết); nút "Chọn nhiều ảnh" (`multiple`, `accept="image/jpeg,image/png"`) và "Chụp từng trang" (`capture="environment"`, mỗi lần một ảnh); khi chọn xong/hủy camera mà không có tệp ⇒ không thay đổi trạng thái.
- [ ] **Bước 4:** `npm run lint` + `npx tsc -b`; commit `feat(frontend): page list UI and hook`.
**Chấp nhận:** biên dịch và lint sạch; hành vi UI kiểm ở Task 19. **Rủi ro:** rò URL, focus bị mất, kéo-thả không có (cố ý dùng nút), vùng bấm nhỏ.

### Task 17: Tích hợp vào `ContractReview` và `ContractReviewFlow` (đường cũ giữ nguyên)

**Cần trước:** Task 13, 14, 15, 16; D-1, D-2. **Files:** sửa `ContractReview.tsx`, `ContractReviewFlow.tsx`; tạo `…/pages/startGate.ts`, `tests/lib/start-gate.test.ts`.
**Produces:**
```ts
export type StartBlock = 'nothing-selected' | 'page-problem' | 'not-acknowledged'
export function startGate(input: { mode: 'file' | 'pages'; hasFile: boolean; pages: readonly ContractPage[]; acknowledged: boolean }): { allowed: true } | { allowed: false; reason: StartBlock }
```
- [ ] **Test (FAIL trước):** `mode:'file'` có tệp + đã tích ⇒ allowed; chưa tích ⇒ `not-acknowledged`; không tệp ⇒ `nothing-selected`; `mode:'pages'` 0 trang ⇒ `nothing-selected`; có trang `problem` ⇒ `page-problem`; 1 trang hợp lệ + đã tích ⇒ allowed; chưa tích ⇒ `not-acknowledged`.
- [ ] **Cài đặt:** (a) `ContractReview` giữ nguyên "Chọn tệp", kéo-thả, `validateFile`, thẻ "Tệp đã chọn" cho `selectedFile`; thêm prop tùy chọn `multi?: MultiPageControls`, `acknowledged`, `onAcknowledgedChange`, `preparing?: { done: number; total: number }`, `onCancelPrepare?`, `prepareMessage?`; hiển thị `PageList` và `DataNotice` (mode theo nguồn) khi ở luồng thật. (b) Nút "Chụp ảnh" cũ thành "Chụp từng trang" vào chế độ nhiều trang (D-1); 1 trang vẫn gửi **tệp gốc**. (c) Chọn tệp cũ khi đang có trang ⇒ `window.confirm("Thay thế các trang đã chọn?")`; thêm trang khi đang có `selectedFile` ⇒ hỏi tương tự; hai nguồn không bao giờ cùng tồn tại. (d) `ContractReviewFlow`: giữ `selectedFile`; thêm `useContractPages()`, `acknowledged`, `preparing`, `AbortController`; `onStart`: dùng `startGate`; nếu pages: `cache.get(signature)` hoặc `resolveUploadFile({kind:'pages', pages}, {rasterizer: createCanvasRasterizer(), signal, onProgress})` rồi `cache.set`; sau đó **như cũ** `live.start(file)`; lỗi chuẩn bị ⇒ thông điệp `PDF_BUILD_ERROR_TEXT`/`PAGE_PROBLEM_TEXT`, **không** gọi mạng, giữ danh sách; `busy` = đang chuẩn bị hoặc đang làm việc; khi đang chuẩn bị mọi điều khiển trang bị vô hiệu; sửa danh sách/đổi nguồn ⇒ hủy chuẩn bị và reset lỗi/`uploadStopped` như `onSelectedFileChange` hiện có; nút "Dừng tạo PDF" chỉ khi đang chuẩn bị, phân biệt rõ với "Hủy tải lên" (chỉ upload) và không có "Hủy review"; hiển thị `UPLOAD_AMBIGUITY_NOTE` dưới lỗi **chỉ ở chế độ nhiều trang**; reset `acknowledged` và `cache` khi rời màn hình/`live.reset()`.
- [ ] **Chạy:** `node --test … tests/lib/start-gate.test.ts` (PASS); `npm run lint`; `npx tsc -b`; `npm run build`; mở thử bằng dev server.
- [ ] Commit `feat(frontend): multi-page contract input in the review flow`.
**Chấp nhận:** `useLiveReview.ts`, `reviewApi.ts` không có thay đổi trong `git diff`; đường cũ chỉ thay đổi ở ô xác nhận (D-2). **Rủi ro:** double-start (ngăn bằng `busy`), mất focus, cạnh tranh sửa danh sách khi đang tạo, văn bản pháp lý.

---

# PHASE 2 — Kiểm chứng

### Task 18: Tương thích backend bằng module thật (G-PDF)

**Cần trước:** Task 12, 6 (probe). **Files:** `tests/compat/emit-sample-pdfs.test.ts`, `tests/compat/backend_pdf_probe.py`.
- [ ] **Test:** `emit-sample-pdfs.test.ts` chỉ chạy khi có biến `PDF_COMPAT_OUT`: dùng `buildContractPdf` thật để ghi các ca của Task 2 (1/2/5 trang, biên 5,5 Mpx) bằng ảnh fixtures; khi không có biến ⇒ `skip` có thông báo.
- [ ] **Chạy:** `PDF_COMPAT_OUT=<tmp> node --test --experimental-strip-types tests/compat/emit-sample-pdfs.test.ts` rồi `PDF_COMPAT_IN=<tmp> PYTHON_DOTENV_DISABLED=1 <backend .venv python> -I tests/compat/backend_pdf_probe.py` từ thư mục `backend`. **Kỳ vọng:** như Task 2; số trang = số ảnh; không đối tượng cấm.
- [ ] Commit; ghi đầu ra vào PR. **Chấp nhận:** đủ bằng chứng để owner chuyển **G-PDF** sang PASSED (sau review độc lập).

### Task 19: Kiểm tra trình duyệt cho tính năng (Chromium, mock mọi request)

**Cần trước:** Task 17, fixtures. **Files:** `tests/browser/multi-page-input.check.js` (sao chép phần mock đăng nhập/API từ `tests/browser/fullscreen.check.js`; request upload được **ghi lại**).
- [ ] **Viết trước (FAIL):** kịch bản và khẳng định: (1) `setInputFiles` 3 ảnh vào "Chọn nhiều ảnh" ⇒ 3 dòng đúng thứ tự; (2) chụp liên tiếp (gọi lại input camera 5 lần) ⇒ 5 dòng, nút thêm bị vô hiệu, lần thứ 6 ⇒ thông báo `role="alert"` nêu **tên** tệp chưa thêm; (3) đổi chỗ/xóa ⇒ vùng `role="status"` công bố đúng, thứ tự cuối khớp; (4) trang có thể trùng ⇒ cờ, **không** bị xóa; hai tệp cùng tên/kích thước/ngày ⇒ **cả hai** có mặt; (5) `corrupt.jpg`, `fake.heic` ⇒ trang lỗi nêu tên, nút bắt đầu bị khóa tới khi xóa; (6) chưa tích ô xác nhận ⇒ không có request nào; tích ⇒ bắt đầu; (7) **request upload:** đúng 1 `POST /api/v1/contracts`, multipart có **một** phần `file`, `Content-Type: application/pdf`, tên khớp mẫu, số trang PDF = số ảnh (đếm `/Type /Page`), kích thước trang = px/2 theo thứ tự, không request thừa, **không** có request tới chunk `pdf-lib` trước khi bấm bắt đầu; (8) 1 trang ⇒ phần `file` là **tệp gốc** (SHA-256 bằng nhau); (9) hủy lúc đang chuẩn bị (làm chậm bằng ảnh `huge-6000x4000`) ⇒ 0 request, danh sách giữ nguyên, thông điệp `PREPARE_CANCELLED_TEXT`; bấm bắt đầu hai lần ⇒ chỉ một lần chuẩn bị/một upload; sửa danh sách trong lúc chuẩn bị bị vô hiệu; (10) thử lại sau lỗi mạng giả lập ⇒ **cùng SHA-256 và tên tệp** gửi lại, cùng `Idempotency-Key` ở bước tạo review nếu upload đã xong; sửa trang ⇒ tệp mới; (11) **không ghi lưu trữ:** sau toàn bộ kịch bản không có khóa nào chứa dữ liệu ảnh trong `localStorage`/`sessionStorage`/IndexedDB/`caches`; số object URL còn lại = 0 sau khi xóa/rời; (12) EXIF 1–8 và PNG trong suốt qua `import('/src/features/contract-review/pages/rasterizer.ts')`: chữ "TOP-LEFT" đúng chỗ, pixel (0,0) trắng; `huge` ⇒ ≤ 2600 px, canvas giải phóng; (13) 320/375/390/430 px và 200% zoom (160–215 px): không tràn ngang, mục tiêu bấm ≥ 44 px.
- [ ] **Chạy** đến khi xanh; commit `test(frontend): multi-page input browser check`.
**Chấp nhận:** 0 thất bại. **Giới hạn:** Chromium; WebKit nếu cài được (`playwright-cli install-browser webkit`), nếu không ghi "chưa kiểm chứng WebKit".

### Task 20: Tương thích đường cũ (G-REGRESSION)

**Cần trước:** Task 17. **Files:** `tests/browser/legacy-upload.check.js`.
- [ ] **Viết trước:** tải PDF, JPEG, PNG bằng "Chọn tệp" và kéo-thả; tích ô xác nhận; bắt request; khẳng định SHA-256 phần `file` = SHA-256 tệp gốc, `filename`, `Content-Type` giống hệt, **chỉ một** trường multipart, không tiêu đề thêm ngoài `Authorization`/thường lệ; không request tới chunk `pdf-lib`; luồng tạo review/poll như cũ (`Idempotency-Key` UUID v4).
- [ ] **Đối chứng:** chạy cùng kịch bản trên `f833501` (worktree riêng, lệnh git đơn giản) **trừ** bước tích ô xác nhận; so sánh cấu trúc request hai bên.
- [ ] Commit. **Chấp nhận:** giống hệt 100%. G-REGRESSION chỉ PASS khi Task 21 cũng xanh.

### Task 21: Hồi quy đầy đủ, khả dụng và bundle

**Cần trước:** Task 19, 20. 
- [ ] Chạy toàn bộ: unit (`168` hiện có + mới), `npm run lint`, `npx tsc -b`, `npm run build`, **tất cả** `tests/browser/*.check.js` (13 hiện có + 2 mới; `saferoom.check.js` cần server 5181 với `VITE_ENABLE_FRONTEND_PREVIEW=true`). Ghi số liệu thật.
- [ ] Bundle: chunk đầu so với đối chứng Task 1 **không tăng** (±1%); chunk `pdf-lib` tách riêng.
- [ ] Khả dụng thủ công/tự động: thứ tự tab, nhãn, focus sau xóa/đổi chỗ, `role=status/alert`, 320–430 px và zoom 200%, giảm chuyển động; ảnh chụp màn hình trước/sau.
**Chấp nhận:** không thất bại mới; ghi rõ mọi mục chưa chạy.

### Task 22: QA iPhone Safari thật (G-MEM — **chỉ owner**)

**Cần trước:** Task 21; build chạy được trên thiết bị (staging/LAN HTTPS hoặc bản preview do owner chỉ định).
- [ ] Checklist (owner ghi mẫu máy + iOS, đánh dấu từng mục đạt/trượt/không thử): chụp 5 trang bằng camera (mỗi lần một ảnh) → danh sách đủ 5 đúng thứ tự; chọn 5 ảnh thư viện (kể cả ảnh lớn); xem trước, xóa, đổi chỗ, thêm; EXIF dọc/ngang; tích xác nhận → tạo PDF → upload → một hợp đồng, một review (kiểm trong mục Hợp đồng); đưa app xuống nền giữa lúc tạo PDF rồi quay lại; tạo PDF 3 lần liên tiếp không tải lại tab; tắt mạng giữa upload rồi thử lại (kiểm số hợp đồng trong lịch sử; **ghi nhận nếu xuất hiện bản trùng** vì upload không idempotent); PDF đơn và ảnh đơn vẫn gửi bình thường; layout 200%/chữ lớn; Web Inspector Memory nếu có Mac.
- [ ] Agent ghi kết quả vào PR/báo cáo; không tự đánh dấu PASS.
**Chấp nhận:** owner ghi **PASS** hoặc **miễn trừ có chủ đích** từng mục (đặc biệt bộ nhớ nếu không có Mac). Không đạt ⇒ quay lại Task 11/16.

### Task 23: Review độc lập và sửa

- [ ] Dispatch reviewer độc lập (fresh agent, tiếng Việt) kiểm: bất biến đường cũ (`git diff` không chạm `useLiveReview.ts`, `reviewApi.ts`, `backend/**`, `docs/api/**`), rò dữ liệu/kho lưu trữ/URL, hủy/ngữ nghĩa retry, tuyên bố riêng tư không có căn cứ, PDF/metadata, tính đúng của test (không vô nghĩa), khả dụng. Sửa **mọi P0/P1** có test; ghi P2/P3 vào PR. Chạy lại Task 21 sau khi sửa.
**Chấp nhận:** "P0/P1 remaining: none".

### Task 24: Tài liệu và chuẩn bị Draft PR (không push khi chưa được phép)

- [ ] Cập nhật `docs/frontend/FRONTEND_GUIDE.md` (mô tả luồng nhiều trang, giới hạn, ghi rõ **API không đổi**) và báo cáo Phase 0 với kết quả cuối; tạo `PR_BODY.md` theo `.github/pull_request_template.md`: bảng cổng với trạng thái thật (`G-PDF`, `G-MEM`, `G-PRIV`, `G-REGRESSION` PASSED hay BLOCKED), bằng chứng test, giới hạn WebKit/thiết bị, hạn chế upload không idempotent, thông tin chưa kiểm chứng.
- [ ] Không merge Draft PR khi còn cổng BLOCKED. Push thường (không force) **chỉ** khi owner cho phép.

---

## Tự rà soát (đã thực hiện khi viết kế hoạch)

- **Phủ spec:** thông số 5 trang/20 MiB/giả thuyết Q2 (Task 8, 12); chọn nhiều ảnh, chụp tuần tự, xem trước/xóa/đổi chỗ (Task 16, 19); chuẩn hóa EXIF/nền/ảnh lớn (Task 3, 11, 19); PDF một hợp đồng một review qua `POST /contracts` (Task 12, 13, 17, 19); đường cũ byte-for-byte (Task 13, 20); không loại trang âm thầm (Task 9, 10, 19); hủy ba giai đoạn (Task 17, 19; không có nút hủy review); xác nhận dữ liệu không bịa (Task 14, 15); bộ nhớ/Safari/iPhone (Task 5, 22); phụ thuộc (Task 1, 7, 21); CER bị loại, chỉ smoke (Task 4).
- **Nhất quán kiểu:** `Size`, `ContractPage`, `Rasterizer`, `NormalizedPage`, `PdfBuildError`, `PageProcessingError`, `UploadSource`, `PreparedCache`, `MultiPageControls`, `startGate` được định nghĩa một lần ở task tạo ra chúng và dùng đúng tên ở task sau.
- **Giới hạn của kế hoạch:** chưa chạy `pdf-lib` hay OCR; số liệu `limits` là giả thuyết tới Task 6; nội dung/URL thông báo dữ liệu chưa có; Task 5/22 cần thiết bị và người thật. Trong mã mẫu chỉ có chữ ký và giá trị cố định, phần thân do người thực thi viết.
