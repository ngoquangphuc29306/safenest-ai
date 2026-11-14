# Kế hoạch triển khai: nhập nhiều trang ảnh hợp đồng → một PDF (SafeNest AI)

> **Dành cho agent thực thi:** BẮT BUỘC dùng `superpowers:subagent-driven-development` (khuyến nghị) hoặc `superpowers:executing-plans` để làm từng task. Các bước dùng checkbox `- [ ]`. **Không bắt đầu thực thi khi owner chưa duyệt kế hoạch này.**

**Mục tiêu:** cho phép chọn nhiều ảnh từ thư viện hoặc chụp nhiều trang liên tiếp, xem trước/thêm/xóa/đổi thứ tự, ghép thành **một** PDF trên máy và gửi qua `POST /contracts` hiện có, ra một hợp đồng và một review AI.

**Kiến trúc:** logic thuần (`.ts`, chạy được bằng `node --test`, môi trường trình duyệt được **tiêm** vào để giả lập lỗi) tách khỏi React. Reducer quản lý danh sách trang; `Rasterizer` chuẩn hóa từng ảnh thành JPEG đúng chiều/cỡ **với một lần giải mã**; `buildContractPdf` nạp động `pdf-lib`; `resolveUploadFile` quyết định tệp gửi (đường cũ trả đúng đối tượng `File` gốc); `PreparationGuard` chặn mọi kết quả bất đồng bộ đã cũ. `ContractReviewFlow` thêm trạng thái "đang tạo PDF"; `useLiveReview` và `reviewApi` **không đổi**.

**Công nghệ:** React 19, TypeScript (`erasableSyntaxOnly`), Vite 8, `node:test` với `--experimental-strip-types`, `playwright-cli` (mock mọi request), `pdf-lib@1.17.1` (ghim chính xác, `import()` động), `.venv` backend + PyMuPDF chỉ để chạy probe đọc-chỉ.

## Trạng thái thực thi (cập nhật Task 24, 2026-11-14, tại `3077bc6`)

Chi tiết và bằng chứng: [báo cáo xác minh Phase 2](../specs/2026-11-12-multi-page-contract-input-phase2-verification.md); khác biệt với spec/plan: [bảng đối chiếu](../specs/2026-11-12-multi-page-contract-input-spec-reconciliation.md). Các checkbox `- [ ]` bên dưới là văn bản kế hoạch gốc, không được tích lại; trạng thái thật nằm ở bảng này.

| Task | Trạng thái | Ghi chú |
|---|---|---|
| 1–4 (Phase 0: dependency, G-PDF spike, EXIF, độ nét) | Xong, có hạng mục còn treo | Báo cáo Phase 0: câu hỏi (a)/(b)/(c) về thiết bị còn PENDING; G-OCR bỏ theo D-4 |
| 5 (thiết bị thật, spike) | Xong một phần | iOS Safari: owner xác nhận + bằng chứng một phần (iPhone 12 Pro Max, iOS 27); Android: owner bỏ qua ở Phase 0 |
| 6 (báo cáo Phase 0) | Xong | Owner duyệt chuyển Phase 1 |
| 7–17 (Phase 1) | Xong | Review độc lập từng task + review cuối Phase 1 (sửa `042c00b`) |
| 18 (G-PDF bằng module thật) | Xong | Probe 7/7, tự kiểm 8/8 (chạy lại ở Task 24) |
| 19 (kiểm tra trình duyệt) | Xong | Chromium + WebKit, giả lập desktop |
| 20 (đường cũ, G-REGRESSION) | Xong | So với base `f833501`; khác biệt cần owner xác nhận: xem bảng đối chiếu #9, #14, #20 |
| 21 (hồi quy, khả dụng, bundle) | **Xong, có ngoại lệ** | Chunk đầu +3.8% vượt ngưỡng ±1%; owner duyệt ngoại lệ 2026-11-14 |
| 22 (QA thiết bị thật) | **BLOCKED** | Bộ QA và tài liệu đã giao; chưa có kết quả M1–M10 kèm thiết bị/bằng chứng; mọi ô UNVERIFIED |
| 23 (review độc lập và sửa) | Xong (các sửa đã commit) | Sửa M1/M2/M3 và lỗi click do `b976a34` gây ra (sửa ở `088d989`); xem báo cáo xác minh |
| 24 (tài liệu, Draft PR) | Xong (chưa tạo PR) | Nội dung Draft PR: [draft-pr](../specs/2026-11-12-multi-page-contract-input-draft-pr.md); không push, không tạo PR |

Cổng: G-PDF và G-REGRESSION có bằng chứng desktop/probe nhưng chưa được owner ghi nhận PASS; **G-MOBILE BLOCKED**, **G-PRIV BLOCKED**, G-DEP chưa đạt `npm audit = 0`. Không merge sản xuất.

**Phạm vi nền tảng:** tính năng chạy trên **trình duyệt web di động Android và iOS**, không chỉ iPhone (xem mục "Nền tảng mục tiêu").

**Spec:** `docs/superpowers/specs/2026-11-12-multi-page-contract-input-design.md` (`bf29830`, đã cập nhật phạm vi đa nền tảng). Spec là thiết kế, **không chứng minh tính khả thi**; Phase 0 phải chứng minh. Kế hoạch này có **một điểm lệch so với spec** (bỏ phát hiện trùng bằng SHA-256, xem D-6); spec chỉ được sửa theo commit tài liệu riêng sau khi owner duyệt.

## Những thay đổi so với bản trước (theo góp ý review)

| # | Góp ý | Xử lý | Task |
|---|---|---|---|
| 1 | Task 12 từ chối 1 trang nhưng Task 18 cần PDF 1 trang | `buildContractPdf` nhận **1–5** trang; "1 trang ⇒ gửi tệp gốc" là việc của `resolveUploadFile` | 12, 13, 18 |
| 2 | Giới hạn 5 trang và test mâu thuẫn | Hành vi thống nhất: còn chỗ thì nhận phần vừa đủ và liệt kê **mọi** tệp thừa; đủ 5 thì các điều khiển thêm bị khóa kèm lời giải thích | 9, 16, 19 |
| 3 | Chống đua bất đồng bộ | Thêm `PreparationGuard` (hủy, đổi trang, điều hướng, unmount, bắt đầu hai lần); run cũ **không bao giờ** gọi upload | 10, 17, 19 |
| 4–5 | Đếm trang/kiểm metadata bằng byte thô | Dùng trình phân tích cấu trúc: `pdf-lib` (trong Node test và trong trang) và PyMuPDF (probe backend) | 2, 12, 18, 19 |
| 6 | Hash SHA-256 cả ảnh trên thiết bị di động | **Bỏ** phát hiện trùng khỏi MVP (bộ nhớ, đơn giản); thumbnail + số trang để người dùng tự nhìn | 9, 10, 16 |
| 7 | Dọn dẹp ≠ thu hồi bộ nhớ | Bộ đếm URL/canvas chỉ chứng minh **đã nhả tham chiếu**; không tuyên bố bộ nhớ đã được hệ điều hành thu hồi | 3, 5, 11, 22 |
| 8 | G-PRIV chỉ chặn bản phát hành | Nội dung thử nghiệm nhãn rõ được phép khi phát triển; kiểm tra cổng phát hành tách riêng; không bịa nội dung/URL | 14, 24 |
| 9 | Test lỗi canvas/giải mã/`toBlob`/nền-trước/kết quả cũ | Rasterizer tiêm môi trường để giả lập lỗi; test guard; kiểm tra sự kiện trang | 10, 11, 17, 19 |
| 10 | Thiết bị di động thật bắt buộc | Không có miễn trừ cho việc thiếu thiết bị; từ yêu cầu "iPhone" mở rộng thành **G-MOBILE** (Android Chrome + iOS Safari); các phép đo công cụ (Mac/USB) là tùy chọn | 5, 22 |
| D-4 | Không gọi Gemini trả phí ở Phase 0 | Task 4 thành kiểm tra độ nét **cục bộ**; OCR trả phí không có trong kế hoạch này | 4 |
| Mobile | Hỗ trợ cả Android và iOS | `G-MEM` (chỉ iPhone) thay bằng **`G-MOBILE`** (10 hạng mục, ma trận thiết bị); thêm `isSupportedImage` (HEIC/HEIF, `type` rỗng), `detectBrowserFeatures` (khả năng trình duyệt), kiểm thử đa nền tảng; mỗi nền tảng có trạng thái PASS/FAIL/UNVERIFIED | 5, 8, 9, 11, 15–17, 19, 21, 22 |

**Vòng review độc lập thứ hai (đã sửa):** `onProgress` của run cũ không được đổi state; `preparing` được tắt ngay sau `claim()` và ở mọi đường hủy; một điểm `claim` duy nhất kể cả khi trúng cache; guard giữ `busy` tới khi công việc cũ dừng hẳn (không giải mã chồng) và bỏ `invalidate()`; thumbnail phải idempotent dưới `StrictMode` và `startGate` chờ thumbnail xong; ẩn trang khi đang chuẩn bị ⇒ hủy (khớp "không upload ngoài ý muốn"); bộ đếm tài nguyên do chính rasterizer cập nhật (test giả có ý nghĩa) và có kiểm canvas trống; `window.__hold` thay cho thời gian chờ trong test đua; ảnh đơn gốc phải trong giới hạn backend (≤ 20 MiB, ≤ 20 Mpx) nếu không thì tạo PDF 1 trang; cập nhật các browser check cũ (ô xác nhận, thứ tự `input[type=file]`); ghim đường dẫn `.venv` có Pillow/PyMuPDF; biên 6 Mpx là "> 6,0 Mpx bị từ chối"; làm rõ "bản phát hành sản xuất" và D-7; thêm ca ảnh 48 MP ở Task 5.

## Ràng buộc chung (nguyên văn từ spec và quyết định của owner)

- Chỉ frontend. **Không** sửa backend, API, DB, pipeline AI; không migration.
- Luồng nhiều ảnh: **tối đa 5 trang ảnh** (`MAX_PAGES = 5`). Không loại tệp âm thầm: mọi tệp không được thêm phải được liệt kê tên.
- PDF sinh ra **≤ 20 MiB** (`MAX_PDF_BYTES = 20 * 1024 * 1024`), gửi qua `POST /contracts` hiện có: một trường `file`, `application/pdf`.
- Giữ nguyên upload PDF đơn và ảnh đơn: đối tượng `File` gốc, byte, tên, `Content-Type` không đổi.
- `pdf-lib@1.17.1` ghim **chính xác**, `import()` động, chỉ sau cổng `G-DEP`.
- Giả thuyết Phase 0 (chưa là cấu hình cuối): cạnh dài **2600 px**, JPEG **0,85**, cảnh báo dưới **1200 px**, trần diện tích **5 500 000 px**; trang PDF (pt) = pixel ÷ 2.
- Backend thật: render ×2 bằng PyMuPDF; mỗi trang `(w·2)·(h·2) ≤ 6 000 000` (gồm biên); ≤ 5 trang; PDF ảnh-only đi đường OCR cả file.
- Không benchmark CER; **không gọi OCR/Gemini trả phí trong Phase 0** (D-4).
- Giữ ngữ nghĩa retry hiện có; **không bao giờ** tuyên bố "tải lên đúng một lần" sau lỗi mạng mơ hồ (upload không có `Idempotency-Key`).
- **Không bịa** cam kết riêng tư, chính sách đồng ý hay URL. `G-PRIV` chặn **bản phát hành sản xuất**; trong phát triển chỉ được dùng nội dung thử nghiệm có nhãn "chưa được duyệt".
- **Không tuyên bố "tương thích đảm bảo" khi chưa có bằng chứng**: mọi nền tảng/trình duyệt chưa thử trên thiết bị thật được báo cáo là **UNVERIFIED**. Emulation của Playwright (Chromium, WebKit) **không thay** cho thiết bị thật.
- Không lưu ảnh/PDF vào `localStorage`/`sessionStorage`/IndexedDB/Cache API; không log tên tệp hay nội dung; không đọc/in `.env` thật.
- Không cài dependency, không push, không merge, không deploy khi chưa được duyệt (xem "Cổng và người duyệt"). Tuân thủ `AGENTS.md` gốc và `frontend/AGENTS.md`.

## Nền tảng mục tiêu và nguyên tắc bằng chứng

| Mức | Nền tảng | Yêu cầu trước bản phát hành sản xuất |
|---|---|---|
| **Chính** | Android Chrome; iOS Safari | **Ít nhất một thiết bị thật mỗi nền tảng** chạy hết G-MOBILE và PASS, có bằng chứng |
| Phụ | Samsung Internet; iOS Chrome (cùng engine WebKit trên iOS) | Smoke test khi có thiết bị; không có ⇒ **UNVERIFIED**, không chặn phát hành nhưng phải ghi trong PR |
| Hồi quy | Desktop Chrome/Edge (Chromium) | Browser check tự động; không cần thiết bị thật |

**"Thiết bị thật" nghĩa là thiết bị vật lý** (điện thoại hoặc máy tính bảng); emulator, simulator, Android Studio AVD, iOS Simulator, hồ sơ giả lập của Playwright và trang trang trại thiết bị trên đám mây **không tính** (nếu owner muốn chấp nhận trang trại thiết bị đám mây thì phải ghi quyết định riêng). Trạng thái mỗi nền tảng chỉ có ba giá trị: **PASS** (có bằng chứng từ thiết bị thật), **FAIL**, **UNVERIFIED** (chưa thử). Một nền tảng chỉ **PASS** khi **cả M1–M10 đều PASS**; có hạng mục FAIL ⇒ nền tảng FAIL; có hạng mục NOT-TESTED (và không FAIL) ⇒ nền tảng **UNVERIFIED** (không PASS). Chỉ một nền tảng chính được thử ⇒ nền tảng kia là UNVERIFIED và **G-MOBILE giữ BLOCKED**. Mọi hành vi trình duyệt mà thiết kế dựa vào (EXIF tự áp dụng khi vẽ `<img>` lên canvas, `capture`/`multiple`, `toBlob`, giới hạn canvas, tab bị hủy khi mở camera) là **giả định cần kiểm chứng trên từng nền tảng chính ở Phase 0**, không phải sự thật đã biết.

## Review Focus (mỗi dòng có test ở task chủ)

1. **Kết quả bất đồng bộ đã cũ** (hủy, rời màn hình, unmount, bấm hai lần, `onProgress` muộn) không bao giờ gọi upload **và không đổi state** (Task 10, 17, 19).
2. **Lỗi cấp phát canvas, giải mã ảnh, `toBlob()` trả `null`/ném lỗi**: không treo, không rò canvas/URL, danh sách giữ nguyên, thử lại được (Task 11, 19).
3. **Ảnh chụp dọc EXIF 6/8** đứng đúng chiều và **PNG trong suốt** có nền trắng (Task 3, 11, 19).
4. **Chọn vượt chỗ còn lại** (ví dụ có 3 trang, chọn thêm 4 tệp): nhận 2, liệt kê tên 2 tệp còn lại; đủ 5 trang: điều khiển thêm bị khóa có giải thích; hai tệp cùng tên/kích thước/ngày đều được nhận (Task 9, 16, 19).
5. **Đưa app xuống nền / `pagehide` / khóa màn hình khi đang tạo PDF**: chuẩn bị bị **hủy** (không upload ngoài ý muốn), danh sách giữ nguyên, bấm lại được; sau khi upload đã bắt đầu thì ẩn trang không làm gì (Task 17, 19, 22).
6. Phụ: camera bị hủy (không có tệp) không đổi trạng thái (Task 16, 19); ảnh 1×1 hoặc tỷ lệ cực đoan (Task 8); **ảnh 24 MP chọn một mình** bị chặn bằng lỗi kiểm tra rõ ràng, không gửi và không tự chuyển thành PDF (Task 8, 17); thumbnail hiển thị được dưới StrictMode (Task 16, 19); **ảnh HEIC/HEIF hoặc `type` rỗng/`application/octet-stream` do bộ chọn Android trả về** (Task 8, 9); **trình duyệt thiếu `toBlob`/canvas** ⇒ chế độ nhiều trang tắt, đường cũ vẫn dùng được (Task 11, 17, 19); **Android: quay lại từ camera làm tab bị hủy/tải lại** ⇒ trạng thái rỗng sạch, không lỗi, không dữ liệu còn trong kho lưu trữ (Task 19, 22).

## Sổ quyết định

**Đã duyệt:** hướng A; Q1 (5 trang, không đổi backend); Q2 (giả thuyết 2600/0,85/1200 chờ Phase 0); Q3 (thông báo + ô xác nhận chưa tích, chỉ dùng văn bản đã duyệt cho bản phát hành); Q4 (`pdf-lib@1.17.1` có điều kiện); CER bị loại khỏi MVP.

**Đã được owner duyệt (2026-11-13), cùng phê duyệt chạy riêng Phase 0 (Task 1–6):**

| ID | Đề xuất | Cần trước |
|---|---|---|
| D-1 | Chụp tuần tự (mỗi lần một ảnh); nút "Chụp ảnh" cũ thành lối vào chế độ nhiều trang; **một trang ⇒ luôn gửi tệp gốc** như hành vi hiện có; ảnh đơn vượt giới hạn (> 20 MiB hoặc > 20 Mpx) **không** được tự chuyển thành PDF mà hiện lỗi kiểm tra | Task 13, 17 |
| D-2 | Thông báo + ô xác nhận không tích sẵn cho **mọi** upload (đổi giao diện đường cũ, không đổi byte) | Task 14, 17 |
| D-3 | Nhận các chỗ còn trống, **báo mọi tệp thừa** | Task 9 |
| D-4 | Không gọi Gemini trả phí ở Phase 0 | Task 4 |
| D-5 | QA thiết bị di động **thật bắt buộc trên Android Chrome và iOS Safari** (G-MOBILE); Samsung Internet/iOS Chrome tùy chọn (UNVERIFIED nếu không thử); công cụ đo bộ nhớ (Safari Web Inspector trên Mac, Chrome remote debugging qua USB) tùy chọn, ghi rõ giới hạn nếu không có | Task 5, 22 |
| D-8 | Được phép cài trình duyệt **WebKit của Playwright** trên máy phát triển (không đổi repo) | Task 3, 19, 21 |
| D-7 | **Không** merge phần có nội dung thông báo dữ liệu thử nghiệm vào môi trường triển khai tự động; PR giữ **Draft** cho tới khi G-PRIV PASS, trừ khi một **cờ tắt tính năng ở sản xuất đã được kiểm chứng** được owner duyệt riêng | Task 24 |
| D-6 | **Không** phát hiện ảnh trùng bằng SHA-256 trong MVP; người dùng tự thấy trùng qua thumbnail và số trang (spec 5.D đã cập nhật) | Task 9, 16 |

## Cổng và người duyệt (tất cả đang **BLOCKED**)

| Cổng | Phải chứng minh | Bằng chứng | Người duyệt | Trạng thái |
|---|---|---|---|---|
| **G-PDF** | PDF do `pdf-lib` tạo được backend chấp nhận: `validate_file`, biên 5,5/6,0 Mpx, `render_pages` ra đúng pixel, đường OCR, ≤ 5 trang; PDF qua trình phân tích cấu trúc (không có đối tượng cấm, metadata trống) | Task 2, 18 | Owner, sau review độc lập | **BLOCKED** |
| **G-MOBILE** | Trên **thiết bị thật Android Chrome và iOS Safari** (ít nhất một thiết bị mỗi nền tảng): 10 hạng mục M1–M10 của Task 22 (chọn nhiều ảnh; chụp tuần tự và quay lại ứng dụng; EXIF/giải mã; JPEG/PNG và xử lý nhẹ nhàng HEIC/HEIF; xem trước/sắp xếp/xóa/thêm; tạo PDF và dọn tài nguyên trên máy ít bộ nhớ; nền↔trước; hủy/retry/mất mạng; bố cục, trợ năng, cảm ứng; xử lý nhẹ nhàng khi thiếu khả năng). Ghi **hệ điều hành, phiên bản trình duyệt, kiểu máy**, PASS/FAIL/UNVERIFIED từng mục và bằng chứng. **Bắt buộc trước khi merge sản xuất; không có miễn trừ cho việc thiếu thiết bị chính; một nền tảng chính chưa thử ⇒ UNVERIFIED ⇒ cổng BLOCKED** | Task 5 (spike) và Task 22 | **Chỉ owner** (thiết bị thật) | **BLOCKED** |
| **G-PRIV** | Nội dung thông báo **đã duyệt** + URL chính sách hợp lệ do owner cung cấp; ô xác nhận không tích sẵn. **Chặn bản phát hành sản xuất, không chặn phát triển** | Task 14, 24 (kiểm tra cổng phát hành) | **Owner** (và pháp lý/vận hành nếu owner yêu cầu) | **BLOCKED** |
| **G-REGRESSION** | PDF đơn/ảnh đơn và review hiện có không đổi: byte, tên, `Content-Type`, không request thừa; toàn bộ test hiện có đạt | Task 20, 21 | Owner, sau review độc lập | **BLOCKED** |
| G-DEP *(phụ)* | `pdf-lib@1.17.1`: `npm audit` = 0, lockfile chỉ gói dự kiến, chunk động tách riêng, chạy được trên các trình duyệt chính (bằng chứng thiết bị thật qua G-MOBILE) | Task 1, 7 (và Task 22) | Owner | **BLOCKED** |

Các cổng của spec được gộp: G-LEGACY (byte đường cũ) và G-CANCEL → kiểm trong G-REGRESSION (Task 19, 20); G-EXIF, G-RETRY, G-INPUT và cổng bộ nhớ → **G-MOBILE** (thay `G-MEM` chỉ-iPhone); G-OCR bỏ theo D-4. **"Bản phát hành sản xuất"** = đưa `dev` lên `main`/triển khai; G-PRIV phải PASS trước đó. Theo D-7, PR giữ Draft cho tới khi G-PRIV PASS (trừ khi một cờ tắt tính năng ở sản xuất đã được kiểm chứng được duyệt riêng), vì `dev` có thể được triển khai tự động. Một cổng chỉ chuyển sang PASSED khi có bằng chứng **và** người duyệt ghi nhận; agent không tự chuyển cổng. Không merge vào nhánh sản xuất khi còn cổng BLOCKED. Kiểm tra độ nét cục bộ (Task 4) là thông tin, không phải cổng.

## Cấu trúc file

Mọi logic thuần là `.ts`, không import CSS/JSX để `node --test` chạy được.

| File | Trách nhiệm |
|---|---|
| `frontend/src/features/contract-review/pages/limits.ts` | Hằng số, `fitWithin`, `pagePoints`, `withinBackendBudget`, `isLowResolution`, `canSendOriginalImage`, `isSupportedImage` |
| `…/pages/errors.ts` | `PageProcessingError`, `PdfBuildError`, `isAbortError` |
| `…/pages/resourceStats.ts` | Bộ đếm chẩn đoán `liveCanvases`, `liveObjectUrls` (không chứa dữ liệu) |
| `…/pages/types.ts` | `ContractPage`, `PageProblem`, `PageWarning`, `NotAddedFile`, `MultiPageControls` |
| `…/pages/pagesState.ts` | `PagesState`, `pagesReducer`, `planAddition`, `pagesSignature` |
| `…/pages/preparedCache.ts` | Bộ nhớ một ô giữ `File` PDF theo chữ ký danh sách trang |
| `…/pages/preparationGuard.ts` | Chặn đua bất đồng bộ khi chuẩn bị PDF |
| `…/pages/rasterizer.ts` | `Rasterizer`, `RasterEnv`, `createBrowserEnv`, `createCanvasRasterizer` |
| `…/pages/capabilities.ts` | `detectBrowserFeatures`, `isMultiPageSupported` (khả năng trình duyệt; tắt chế độ nhiều trang khi thiếu) |
| `…/pages/pdfLib.ts`, `…/pages/buildContractPdf.ts` | Điểm nạp động `pdf-lib`; ghép PDF 1–5 trang |
| `…/pages/resolveUploadFile.ts` | `UploadSource`, `resolveUploadFile` |
| `…/pages/startGate.ts` | Khi nào được bấm bắt đầu |
| `…/pages/dataNotice.ts`, `DataNotice.tsx` | Nội dung thông báo (thử nghiệm tới khi được duyệt) và ô xác nhận |
| `…/pages/pageMessages.ts` | Mọi thông điệp tiếng Việt |
| `…/pages/useContractPages.ts`, `PageList.tsx`, `pages.css` | Hook React, danh sách trang, kiểu dáng |
| `frontend/tests/lib/{page-limits,pages-state,prepared-cache,preparation-guard,rasterizer,capabilities,build-contract-pdf,resolve-upload-file,start-gate,data-notice,page-messages}.test.ts` | Unit test |
| `frontend/tests/fixtures/pages/*`, `make_page_fixtures.py` | Ảnh tổng hợp (EXIF 1–8, PNG trong suốt, 6000×4000, hỏng, HEIC giả) |
| `frontend/tests/compat/emit-sample-pdfs.test.ts`, `backend_pdf_probe.py` | Tương thích backend và kiểm cấu trúc (G-PDF) |
| `frontend/tests/browser/{multi-page-input,legacy-upload}.check.js` | Kiểm tra trình duyệt |
| `docs/superpowers/specs/2026-11-12-multi-page-contract-input-phase0-findings.md` | Báo cáo Phase 0 (kèm ma trận thiết bị) |
| `docs/superpowers/specs/2026-11-12-multi-page-contract-input-mobile-qa.md` | Bản ghi bằng chứng G-MOBILE (tạo ở Task 22): thiết bị, OS, trình duyệt, PASS/FAIL/UNVERIFIED từng hạng mục |

Sửa: `ContractReview.tsx`, `ContractReviewFlow.tsx`, `frontend/package.json` + `package-lock.json` (Task 7). **Không** sửa: `useLiveReview.ts`, `reviewApi.ts`, `backend/**`, `docs/api/**`.

## Thứ tự phụ thuộc

```
Phase 0:  1 ─► 3 ─► 2 ─► 6     3 ─► 5 ─► 6        4 (cục bộ) sau 2 ─► 6
                                6 = cổng sang Phase 1 (owner duyệt)
Phase 1:  7 ─► 8 ─► 9
               8 ─► 10          8 ─► 11          7,8 ─► 12
               7,8,9,11,12 ─► 13
               8,9 ─► 15        8 ─► 14          (14, 15 độc lập với 10–13)
               9,10,11,13,15 ─► 16 ─► 17 (17 cần thêm 14)
Phase 2:  3,6,12 ─► 18 ;  17 ─► 19, 20 ─► 21 ─► 22 (owner) ─► 23 ─► 24
```

Nhánh: Phase 0 trên nhánh vứt bỏ `spike/multipage-pdf-feasibility` (từ `feat/mobile-multi-page-contract-input`) trong **worktree riêng có thể xóa**; **chỉ sao chép** fixtures, probe và báo cáo về nhánh tính năng. Phase 1–2 trên `feat/mobile-multi-page-contract-input`.

Lệnh dùng chung (từ `frontend/`): unit `node --test --experimental-strip-types tests/lib/<file>.test.ts`; toàn bộ `node --test --experimental-strip-types "tests/**/*.test.ts"`; `npm run lint`, `npx tsc -b`, `npm run build`; trình duyệt `playwright-cli run-code --filename=tests/browser/<name>.check.js` với dev server `VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort`. Probe backend: `PYTHON_DOTENV_DISABLED=1 E:\project\safenest-ai\backend\.venv\Scripts\python.exe -I …` chạy với thư mục làm việc là `backend` của worktree này (worktree này **không** có `.venv` riêng; interpreter trên đã chạy được probe có Pillow và PyMuPDF 1.27.1), không đọc `.env`. **Lưu ý đã kiểm chứng:** `playwright-cli run-code` **không có** `fs`/`crypto` của Node (`require`/`import('node:…')` đều lỗi); mọi phân tích PDF, băm SHA-256 trong browser check phải chạy **trong trang** (`page.evaluate`) hoặc ở Node test/probe Python.

---

# PHASE 0 — Khả thi kỹ thuật (spike, không merge)

### Task 1: Cài `pdf-lib` trên nhánh spike và đo phụ thuộc (G-DEP)

**Cần trước:** owner duyệt kế hoạch và cho phép cài **trên nhánh spike**. **Files:** `frontend/package.json`, `package-lock.json` (chỉ trên spike); `frontend/spike/pdfLoader.ts`.
- [ ] **Bước 1:** `git switch -c spike/multipage-pdf-feasibility feat/mobile-multi-page-contract-input`; `npm run build` **trước khi cài**, ghi tên chunk + KB + gzip làm đối chứng.
- [ ] **Bước 2:** `npm install --save-exact pdf-lib@1.17.1`. Kỳ vọng: `"pdf-lib": "1.17.1"` không có `^`.
- [ ] **Bước 3:** `npm audit` (0 lỗ hổng); `npm ls pdf-lib pako @pdf-lib/upng @pdf-lib/standard-fonts tslib`; `git diff package-lock.json` chỉ thêm các gói đó; ghi giấy phép (MIT).
- [ ] **Bước 4:** `pdfLoader.ts` với `await import('pdf-lib')`; `npm run build`; ghi: chunk đầu **không đổi**, chunk động tách riêng (tên, KB, gzip). Ghi số liệu vào bản nháp báo cáo (Task 6); không commit lên nhánh tính năng.
**Chấp nhận:** audit = 0; lockfile đúng; chunk động tách. **Rủi ro:** chuỗi cung ứng, bundle.

### Task 2: PDF do `pdf-lib` tạo so với backend thật (G-PDF, phần spike)

**Cần trước:** Task 1, 3 (fixtures). **Files:** `frontend/spike/make-pdfs.mjs`, `frontend/spike/backend_pdf_probe.py` (khởi đầu từ probe ngoài repo `…/tmp/pdfbudget_probe.py`).
- [ ] **Bước 1 (probe trước):** probe đọc thư mục `PDF_COMPAT_IN`; với **mỗi** PDF in ra: `validate_file`, định tuyến (embedded hay OCR), `render_pages` (kích thước từng trang) hoặc `document_exceeds_review_limits`, và **kiểm cấu trúc bằng PyMuPDF**: `doc.page_count`, `page.rect`, `page.rotation == 0`, `len(page.get_images()) == 1` mỗi trang, `page.get_text() == ''`, `doc.metadata` mọi trường rỗng/`None`, `doc.is_encrypted == False`, `doc.embfile_count() == 0`, `doc.is_form_pdf == False`, và trong catalog (`doc.xref_get_key(doc.pdf_catalog(), key)`) không có `OpenAction`, `AA`, `Names`, `AcroForm`, `JavaScript`. Chạy trên một PDF PyMuPDF để xác nhận probe đúng.
- [ ] **Bước 2:** `make-pdfs.mjs` tạo bằng `pdf-lib` (`PDFDocument.create({ updateMetadata: false })`, `embedJpg`, `drawImage`) các ca: 2600×1950 (trang 1300×975), 1950×2600, 2500×2200 (đúng 5,5 Mpx), 2600×2600 (phải bị từ chối), 3000×4000 với pt = px (phải bị từ chối), trang 1500×1000 pt (đúng biên, phải được nhận), trang 1500,5×1000 pt (phải bị từ chối), 1 trang, 5 trang, 6 trang (phải bị từ chối). *(Spec ghi "≥ 6,0 Mpx" bị từ chối: sửa thành "> 6,0 Mpx" trong commit tài liệu spec, Task 24.)*
- [ ] **Bước 3:** chạy probe. **Tiêu chí:** `rect` = px/2; render = px ±1; chấp nhận ≤ 6,0 Mpx **gồm đúng 6 000 000 px** (trang 1500×1000 pt) và từ chối **> 6,0 Mpx** (ví dụ trang 1500,5×1000 pt = 6 002 000 px), đúng biên; đi đường OCR; `validate_file` (pypdf strict) chấp nhận; không đối tượng cấm; metadata trống.
- [ ] **Bước 4:** bất kỳ tiêu chí trượt (đặc biệt strict pypdf): ghi nguyên văn lỗi, **dừng** và báo owner; không tự đổi thư viện.
**Chấp nhận:** bảng kết quả đầy đủ; G-PDF (phần spike) PASS/FAIL có bằng chứng.

### Task 3: Fixtures tổng hợp và kiểm tra EXIF trên Chromium (và WebKit nếu có)

**Files:** `frontend/tests/fixtures/make_page_fixtures.py`, `frontend/tests/fixtures/pages/*`, `frontend/spike/feasibility.html` + `feasibility.ts`.
- [ ] **Bước 1:** `make_page_fixtures.py` (Pillow trong `.venv` backend) sinh dữ liệu **tổng hợp**: `orientation-1.jpg … orientation-8.jpg` (chữ "TOP-LEFT" ở góc trên-trái trước khi áp EXIF, gắn thẻ orientation 1–8), `transparent.png` (nền alpha 0, chữ đen), `huge-6000x4000.jpg`, `tiny-300x200.jpg`, `make_page_fixtures.py --worst-case <thư mục>` (không commit đầu ra) sinh **5 ảnh 12 MP (4000×3000) có kết cấu khó nén** để thử PDF 5 trang trường hợp xấu nhất, `huge-8000x6000.jpg` (48 MP) và `huge-12000x9000.jpg` (108 MP) (ảnh phẳng dễ nén, file nhỏ, nhưng giải mã rất nặng), `corrupt.jpg` (byte rác), `fake.heic` và `fake.heif` (byte rác). Tổng < 4 MB; script ghi cách tái tạo.
- [ ] **Bước 2:** `feasibility.ts` (trang spike): nút chạy EXIF (`<img>` + canvas, nền trắng, JPEG 0,85), nút tạo PDF từ ảnh chọn rồi gửi tới receiver LAN `frontend/spike/receiver.mjs`; bộ đếm `window.__spike = { objectUrls, canvases }` (chỉ đếm tham chiếu đã nhả).
- [ ] **Bước 3:** Playwright Chromium (và WebKit nếu D-8 cho phép; Chromium là chính, WebKit là bổ sung): mỗi `orientation-N.jpg` có chữ "TOP-LEFT" đúng chỗ (đọc pixel; 5–8 đổi chỗ rộng/cao); `transparent.png` pixel (0,0) trắng; `huge-6000x4000.jpg` ra ≤ 2600 px, ≤ 5,5 Mpx.
**Chấp nhận:** 8/8 hướng đúng trên Chromium (và WebKit nếu chạy được); nền trắng; hạ cỡ đúng. Emulation **không thay** thiết bị thật (Task 5). Nếu `<img>` + canvas sai hướng trên **bất kỳ** nền tảng chính (Android Chrome hoặc iOS Safari) ⇒ đổi phương án (ví dụ đọc thẻ EXIF orientation) ở Task 6, không phải Task 11.

### Task 4: Kiểm tra độ nét cục bộ (D-4: không gọi OCR/Gemini trả phí)

**Cần trước:** Task 2. **Phạm vi:** thông tin, **không phải cổng**; không CER, không dữ liệu ground-truth, không OCR bên ngoài.
- [ ] **Bước 1:** tạo 1–2 trang hợp đồng **giả** tiếng Việt (chữ có dấu dày cỡ 10 pt, một số tiền, một ngày) thành ảnh; chạy qua chuẩn hóa mặc định (2600 px, 0,85), ghép PDF, rồi `render_pages` của backend ra PNG đúng như pipeline thấy.
- [ ] **Bước 2:** đưa các PNG vào báo cáo để owner xem bằng mắt: dấu thanh còn tách bạch không; đo chiều cao pixel của chữ 10 pt. Ghi nhận, không đặt ngưỡng đạt/trượt tự chế.
**Chấp nhận:** ảnh minh họa và số đo trong báo cáo. OCR thật chỉ làm sau, ở staging, theo quyết định riêng của owner (ngoài kế hoạch này).

### Task 5: Thiết bị di động thật — spike (G-MOBILE, phần spike — do owner thực hiện)

**Cần trước:** Task 3; D-5. Chỉ owner có thiết bị. **Hai nền tảng chính bắt buộc: Android Chrome và iOS Safari** (một thiết bị mỗi nền tảng là đủ cho spike); Samsung Internet và iOS Chrome nếu có (smoke). Mỗi thiết bị có một dòng trong ma trận thiết bị (kiểu máy, OS, trình duyệt + phiên bản, RAM nếu biết). Nền tảng không thử ⇒ **UNVERIFIED**.
- [ ] **Bước 1:** agent chạy `vite --host` + receiver LAN và đưa owner danh sách thao tác (cùng một danh sách cho mọi thiết bị để so sánh). Lưu ý: trang HTTP trên LAN **không phải secure context** (không có `crypto.subtle`; một số tính năng trình duyệt có thể khác HTTPS) và receiver là **khác origin**, nên receiver phải trả `Access-Control-Allow-Origin` (và xử lý `OPTIONS`); kết quả cuối cùng vẫn phải xác nhận trên bản HTTPS ở Task 22.
- [ ] **Bước 2 (owner, trên từng thiết bị):** chạy EXIF với `orientation-1..8.jpg` (chép vào thư viện ảnh) và **ảnh camera thật** dọc/ngang; tạo PDF 5 trang từ 5 ảnh 12 MP (thư viện) rồi 5 ảnh vừa chụp; thử **ảnh 48 MP và 108 MP** (fixtures, và camera nếu máy hỗ trợ) để kiểm **xử lý có giới hạn và thất bại nhẹ nhàng** (không yêu cầu thành công trên máy ít bộ nhớ): ghi ảnh được hạ cỡ thành công, bị báo lỗi, hay tab crash/tải lại; **3 lần liên tiếp**; thử `capture` (mỗi lần một ảnh) và **quay lại ứng dụng sau camera** (trên Android **ghi tab có bị tải lại/hủy không**, mất trang đã chọn không), `multiple` (bộ chọn có cho chọn nhiều không), HEIC/HEIF và tệp có `type` rỗng (tệp trả về là gì, tên, MIME); đưa trình duyệt xuống nền rồi quay lại giữa lúc tạo PDF; tắt mạng giữa upload rồi thử lại.
- [ ] **Bước 3:** ghi nhận tách bạch, **không trộn**: **Hành vi an toàn quan sát được (bắt buộc):** (a) **bộ đếm** `window.__spike` về 0 (chỉ chứng minh nhả tham chiếu); (b) **quan sát**: tab không tự tải lại/crash qua 3 lần, giao diện còn dùng được, lỗi được báo rõ. **Đo bằng công cụ (tùy chọn):** (c) **đo thật** nếu có công cụ (iOS: Safari Web Inspector trên Mac; Android: Chrome remote debugging qua USB, `chrome://inspect`, hoặc `adb shell dumpsys meminfo <gói trình duyệt>`) — đỉnh và mức sau dọn. Lưu ý: ảnh chụp heap (heap snapshot) **không** thể hiện bộ nhớ giải mã bitmap/native/GPU nên không đủ để kết luận bộ nhớ được thu hồi. **Không** tuyên bố "bộ nhớ đã được thu hồi" nếu thiếu (c); ghi rõ giới hạn đó.
- [ ] **Bước 4:** PDF từ mỗi thiết bị đến receiver → chạy probe Task 2.
**Chấp nhận (đề xuất):** với mỗi nền tảng chính: không crash/tải lại không giải thích được; bộ đếm = 0; EXIF 8/8 hoặc ghi hướng sai; PDF thật qua probe; hành vi HEIC/HEIF và `type` rỗng được ghi lại. G-MOBILE **không** PASS nếu thiếu một trong hai nền tảng chính.

### Task 6: Báo cáo Phase 0 và cổng sang Phase 1

**Files:** `docs/superpowers/specs/2026-11-12-multi-page-contract-input-phase0-findings.md` (nhánh tính năng; kèm fixtures và `backend_pdf_probe.py` sao chép từ spike).
- [ ] Báo cáo: số liệu Task 1; bảng probe Task 2; EXIF/nền trong suốt/ảnh lớn (Chromium, WebKit nếu chạy được, **và từng thiết bị thật** trong **ma trận thiết bị**); bộ nhớ (ba mức như Task 5, theo từng thiết bị); **các quyết định dự phòng phải chốt tại đây:** (a) EXIF có tự áp dụng đúng trên cả Android Chrome và iOS Safari không, nếu không ⇒ thêm đọc EXIF orientation trước Phase 1; (b) giải mã ảnh 48/108 MP có làm crash tab trên nền tảng nào không, nếu có ⇒ thêm bước kiểm kích thước từ header JPEG/PNG (đọc vài KB đầu tệp) để từ chối ảnh quá lớn **trước** khi giải mã (`MAX_SOURCE_PIXELS` do số liệu quyết định); (c) tần suất tab bị hủy khi mở camera trên Android và có cần thông báo "hãy chọn lại ảnh" không; (d) cách mỗi nền tảng trả về HEIC/HEIF và `type` rỗng; **nếu (a) hoặc (b) xảy ra, kế hoạch này chưa gán task cho nhánh dự phòng (cố ý): dừng và xin một bản sửa kế hoạch riêng (thêm `MAX_SOURCE_PIXELS` + đọc kích thước header, hoặc đọc EXIF) trước khi sang Phase 1**; độ nét cục bộ; **giá trị `limits` cuối đề xuất** (giữ hay đổi 2600/0,85/1200/5,5 Mpx, có lý do); phương án chỉnh hướng ảnh; bảng cổng với trạng thái thật.
- [ ] Commit chỉ tài liệu + fixtures + probe (`docs(phase0): …`). Xóa/giữ nhánh spike theo owner.
- [ ] **Dừng, xin owner duyệt** sang Phase 1 và duyệt G-DEP. G-PDF trượt, hoặc EXIF/giải mã không khả thi trên một nền tảng chính ⇒ dừng, báo, đề xuất hướng thay. Nền tảng chưa thử ghi **UNVERIFIED**.
**Chấp nhận:** owner ghi nhận bằng văn bản các cổng và giá trị `limits`.

---

# PHASE 1 — Triển khai (nhánh `feat/mobile-multi-page-contract-input`)

Quy ước: **test trước, thấy FAIL**, mã tối thiểu, thấy PASS, `npm run lint`, commit. Với `node --test`: import tương đối trong `pages/*.ts` có đuôi `.ts`, import kiểu dùng `import type`, không `enum`/tham số-thuộc-tính (`erasableSyntaxOnly`) (`feat(frontend): …` + dòng ghi công theo chỉ dẫn phiên).

### Task 7: Thêm `pdf-lib@1.17.1` chính thức
**Cần trước:** Task 6 được duyệt. **Files:** `frontend/package.json`, `package-lock.json`.
- [ ] `npm install --save-exact pdf-lib@1.17.1`; `npm audit`; `git diff` chỉ `package.json` + lockfile; `npm run build`; commit `chore(frontend): add pdf-lib@1.17.1 (exact pin, dynamically imported)`.
**Chấp nhận:** như Task 1 Bước 2–4; chunk đầu không đổi.

### Task 8: `limits.ts`, `errors.ts`, `resourceStats.ts`
**Files:** tạo ba file trên và `tests/lib/page-limits.test.ts`. **Produces:**
```ts
export const MAX_PAGES = 5, MAX_PDF_BYTES = 20 * 1024 * 1024, MAX_LONG_EDGE_PX = 2600, MAX_PIXELS = 5_500_000,
  JPEG_QUALITY = 0.85, WARN_LONG_EDGE_PX = 1200, BACKEND_MAX_PAGE_PIXELS = 6_000_000, BACKEND_RENDER_SCALE = 2,
  BACKEND_MAX_IMAGE_PIXELS = 20_000_000                 // backend `MAX_IMAGE_PIXELS`: ảnh gốc lớn hơn bị từ chối (415)
export interface Size { width: number; height: number }
export function fitWithin(size: Size, limits?: { maxLongEdge: number; maxPixels: number }): Size  // mặc định MAX_LONG_EDGE_PX/MAX_PIXELS; giữ tỷ lệ, không phóng to, số nguyên ≥ 1; RangeError nếu cạnh ≤ 0/không hữu hạn
export function pagePoints(size: Size): Size                      // pixel ÷ 2
export function withinBackendBudget(points: Size): boolean        // (w·2)(h·2) ≤ 6 000 000, gồm biên
export function isLowResolution(size: Size): boolean              // cạnh dài < WARN_LONG_EDGE_PX
export function canSendOriginalImage(file: { size: number }, sourceSize: Size): boolean   // file.size ≤ MAX_PDF_BYTES && pixel ≤ BACKEND_MAX_IMAGE_PIXELS (dùng cho lỗi kiểm tra của ảnh đơn, Task 17; không bao giờ để tự chuyển sang PDF)
export function isSupportedImage(file: { type: string; name: string }): boolean              // type ∈ {image/jpeg, image/png}, hoặc type là '' / 'application/octet-stream' (bộ chọn Android) và tên có đuôi .jpg/.jpeg/.png (không phân biệt hoa thường); HEIC/HEIF và mọi loại khác ⇒ false
// errors.ts
export type PageProcessingCode = 'decode-failed' | 'canvas-failed' | 'encode-failed' | 'aborted'
export class PageProcessingError extends Error { code: PageProcessingCode }   // gán trường tường minh (erasableSyntaxOnly)
export type PdfBuildErrorCode = 'no-pages' | 'too-many-pages' | 'too-large' | 'aborted' | 'failed'
export class PdfBuildError extends Error { code: PdfBuildErrorCode }
export function isAbortError(error: unknown): boolean             // một trong hai lỗi trên có code 'aborted'
// resourceStats.ts
export const resourceStats: { liveCanvases: number; liveObjectUrls: number }   // chẩn đoán: chỉ đếm tham chiếu chưa nhả, không phải bộ nhớ hệ điều hành
```
(Nếu báo cáo Phase 0 đổi giá trị, dùng giá trị owner đã duyệt.)
- [ ] **Test (FAIL trước):** `fitWithin({3000,4000}) → {1950,2600}`; `({4000,3000}) → {2600,1950}`; `({3000,3000})`: `w===h`, `w*h ≤ 5_500_000`; `({800,600})` không đổi; `({10000,100})` cạnh dài 2600, cạnh ngắn ≥ 1; `({1,1})` không đổi; `({0,10})` và `({NaN,10})` ném `RangeError`; `fitWithin({3000,4000},{maxLongEdge:320,maxPixels:200000})` có cạnh dài ≤ 320; `pagePoints({1950,2600}) → {975,1300}`; `withinBackendBudget`: `({1300,1300})` false, `({1250,1100})` true, `({1500,1000})` true, `({3000,4000})` false; **thuộc tính:** với mọi cỡ trong `[1×1, 800×600, 3000×4000, 6000×4000, 8000×6000, 10000×100, 100×10000]`, `withinBackendBudget(pagePoints(fitWithin(s)))` là true; `isLowResolution({1199,800})` true, `({1200,800})` false; `isSupportedImage`: `('image/jpeg','a.jpg')` true; `('image/png','a.png')` true; `('','IMG_1.JPG')` true; `('application/octet-stream','x.png')` true; `('','IMG_1.HEIC')` false; `('image/heic','a.heic')` false; `('image/heif','a.heif')` false; `('image/webp','a.webp')` false; `('','noext')` false; `canSendOriginalImage({size:5e6},{4000,3000})` true; `({size:5e6},{6000,4000})` (24 MP) false; `({size:21*1024*1024},{1000,1000})` false; `isAbortError(new PdfBuildError('aborted'))` và `new PageProcessingError('aborted')` true, `new Error()` false.
- [ ] Cài đặt (`Math.floor` để không vượt trần); PASS; commit `feat(frontend): page limits, errors and resource counters`.
**Chấp nhận:** test xanh.

### Task 9: `types.ts` và `pagesState.ts`
**Cần trước:** Task 8. **Files:** `…/pages/types.ts`, `…/pages/pagesState.ts`, `tests/lib/pages-state.test.ts`. **Produces:**
```ts
export type PageProblem = 'unsupported-type' | 'empty-file' | 'decode-failed'
export type PageWarning = { kind: 'low-resolution' }
export interface ContractPage { id: string; file: File; problem?: PageProblem; warnings: PageWarning[]; sourceSize?: Size }   // sourceSize: cỡ pixel gốc sau EXIF, từ lần giải mã thumbnail
export interface NotAddedFile { name: string }
export type StartBlock = 'nothing-selected' | 'page-problem' | 'thumbnails-pending' | 'single-image-too-large' | 'not-acknowledged'   // dùng bởi startGate (Task 17) và pageMessages (Task 15)
export interface PagesState { pages: ContractPage[]; notAdded: NotAddedFile[] }
export type PagesAction =
  | { type: 'add'; pages: ContractPage[]; notAdded: NotAddedFile[] }     // nối pages; nối notAdded; tràn quá MAX_PAGES chuyển sang notAdded
  | { type: 'patch'; id: string; patch: Partial<Pick<ContractPage, 'problem' | 'warnings' | 'sourceSize'>> }
  | { type: 'remove'; id: string } | { type: 'move'; id: string; direction: 'up' | 'down' }
  | { type: 'dismissNotAdded' } | { type: 'clear' }
export const emptyPages: PagesState
export function pagesReducer(state: PagesState, action: PagesAction): PagesState
export function planAddition(existing: number, files: readonly File[], newId: () => string): { pages: ContractPage[]; notAdded: NotAddedFile[] }
export function pagesSignature(pages: readonly ContractPage[]): string   // id theo thứ tự, nối '|'
export function isAtCapacity(state: PagesState): boolean                  // pages.length >= MAX_PAGES
```
- [ ] **Test (FAIL trước):** `isAtCapacity` false với 4 trang, true với 5; `planAddition(3, 4 tệp)` ⇒ 2 trang + `notAdded` đúng **tên và thứ tự** 2 tệp cuối; `planAddition(5, 3 tệp)` ⇒ 0 trang + cả 3 tên trong `notAdded`; tệp HEIC/HEIF (`image/heic`, hoặc `type:''` với tên `.heic`/`.heif`) ⇒ trang `problem:'unsupported-type'` và **vẫn tính vào chỗ**; tệp `type:''` tên `IMG_1.jpg` (Android) ⇒ **được nhận** như ảnh hợp lệ (dùng `isSupportedImage`); tệp rỗng ⇒ `'empty-file'`; hai tệp cùng tên, kích thước, `lastModified` ⇒ **cả hai** được thêm (không loại theo tên/kích thước/ngày); hai lần `add` có tràn liên tiếp ⇒ `notAdded` **tích lũy đủ cả hai lần** cho tới `dismissNotAdded`; reducer: `move` ở đầu/cuối no-op, `remove`, `clear`; không bao giờ có 6 trang; `pagesSignature` đổi khi đổi chỗ/xóa; không đổi `state` đầu vào (bất biến).
- [ ] Cài đặt; PASS; commit.
**Chấp nhận:** mọi tệp không vào danh sách đều xuất hiện trong `notAdded` (D-3). Không có phát hiện trùng (D-6).

### Task 10: `preparedCache.ts` và `preparationGuard.ts` (chống đua bất đồng bộ)
**Cần trước:** Task 8. **Files:** `…/pages/preparedCache.ts`, `…/pages/preparationGuard.ts`, `tests/lib/prepared-cache.test.ts`, `tests/lib/preparation-guard.test.ts`. **Produces:**
```ts
export interface PreparedCache { get(signature: string): File | undefined; set(signature: string, file: File): void; clear(): void }
export function createPreparedCache(): PreparedCache
export interface PreparationRun {
  readonly signature: string; readonly signal: AbortSignal
  claim(): boolean   // true tối đa MỘT lần, và chỉ khi run chưa bị cancel (signal chưa abort)
  end(): void        // gọi trong `finally` khi công việc bất đồng bộ của run đã thật sự dừng
}
export interface PreparationGuard {
  begin(signature: string): PreparationRun | null   // null nếu còn run chưa `end()` (kể cả run đã bị cancel nhưng chưa dừng hẳn): không bao giờ có hai lần giải mã nặng chạy chồng
  cancel(): void                                    // người dùng hủy, điều hướng, unmount, pagehide, ẩn trang: abort run hiện có; idempotent; không làm hỏng `begin` về sau
  readonly busy: boolean                            // true từ `begin` tới `end()`
}
export function createPreparationGuard(): PreparationGuard   // mỗi lần gọi là một thể hiện riêng (không singleton mô-đun)
```
Quy tắc: chỉ được đụng tới cache, state hoặc mạng **sau** `claim()` true; `claim()` false ⇒ thoát im lặng. Mọi callback tiến độ gọi ra ngoài phải được bọc `if (run.signal.aborted) return`.
- [ ] **Test cache (FAIL trước):** `set(sig,f)` rồi `get(sig) === f` (cùng đối tượng); chữ ký khác ⇒ `undefined`; `set` chữ ký mới thay ô cũ; `clear()`.
- [ ] **Test guard (FAIL trước):** `begin('a')` hai lần liên tiếp ⇒ lần hai `null`; `cancel()` ⇒ `signal.aborted`, `claim()` false, nhưng **`begin('a')` vẫn `null` cho tới khi `end()`** (`busy` còn true); sau `end()` ⇒ `begin` được; `cancel()` khi không có run ⇒ no-op không ném, `begin` sau đó vẫn được (an toàn với React StrictMode: cleanup chạy ngay lúc mount); `claim()` true đúng một lần rồi false; `claim()` sau abort luôn false; **kết quả cũ:** run1 bị `cancel()`, run1 `end()`, rồi run2 `begin` ⇒ `run1.claim()` false và `run2.claim()` true dù run1 hoàn thành sau; hai thể hiện guard độc lập.
- [ ] Cài đặt; PASS; commit.
**Chấp nhận:** test xanh.

### Task 11: `rasterizer.ts` (một lần giải mã, môi trường tiêm được)
**Cần trước:** Task 8. **Files:** `…/pages/rasterizer.ts`, `…/pages/capabilities.ts`, `tests/lib/rasterizer.test.ts`, `tests/lib/capabilities.test.ts`. **Produces:**
```ts
export interface RasterCanvas { draw(source: unknown, size: Size): void; looksBlank(): boolean; toJpeg(quality: number): Promise<Blob | null>; release(): void }   // draw tô nền trắng rồi vẽ; ném lỗi nếu cấp phát/vẽ thất bại; looksBlank lấy mẫu một bản thu nhỏ (≈ 32×32), true nếu mọi mẫu giống hệt nhau (**giả định** canvas có thể trống hoặc bị mất khi thiếu bộ nhớ trên một số thiết bị; Phase 0 xác nhận có xảy ra thật không); release đặt width = 0
export interface RasterEnv { createObjectURL(blob: Blob): string; revokeObjectURL(url: string): void; loadImage(url: string): Promise<{ size: Size; source: unknown }>; createCanvas(size: Size): RasterCanvas }
export interface RasterResult { jpeg: Blob; size: Size; sourceSize: Size }
export interface Rasterizer { rasterize(file: File, options: { maxLongEdge: number; maxPixels: number; quality: number; signal?: AbortSignal }): Promise<RasterResult> }
export function createBrowserEnv(): RasterEnv                      // <img> + <canvas>; **giả định** trình duyệt tự áp EXIF khi vẽ (kiểm ở Phase 0 trên từng nền tảng chính)
// capabilities.ts
export interface BrowserFeatures { fileApi: boolean; objectUrl: boolean; canvas: boolean; toBlob: boolean; blobArrayBuffer: boolean }   // blobArrayBuffer: `Blob.prototype.arrayBuffer` (Task 12 dùng)
export function detectBrowserFeatures(scope?: { File?: unknown; URL?: { createObjectURL?: unknown }; document?: { createElement(tag: string): { getContext?: unknown } }; HTMLCanvasElement?: { prototype: { toBlob?: unknown } }; Blob?: { prototype: { arrayBuffer?: unknown } } }): BrowserFeatures   // mặc định dùng globalThis; không ném lỗi
export function isMultiPageSupported(features: BrowserFeatures): boolean    // cả năm đều true
export function createCanvasRasterizer(env?: RasterEnv, options?: { encodeTimeoutMs?: number }): Rasterizer   // encodeTimeoutMs mặc định 30 000: `toJpeg` không phản hồi ⇒ 'encode-failed'
```
Luồng: `createObjectURL` → `loadImage` (một lần) → `fitWithin` → `createCanvas` → `draw` → `looksBlank` → `toJpeg` → trong `finally` luôn `release()` canvas và `revokeObjectURL`. **`createCanvasRasterizer` tự cập nhật `resourceStats`** (tăng khi `createObjectURL`/`createCanvas` thành công, giảm khi `revokeObjectURL`/`release`), nên test với môi trường giả là test thật.
- [ ] **Test (FAIL trước, `RasterEnv` giả ghi lại lời gọi):** thành công `{3000,4000}` ⇒ `createCanvas` gọi một lần với `{1950,2600}`, `rasterize` trả `size {1950,2600}`, `sourceSize {3000,4000}`; **lỗi giải mã** (`loadImage` reject) ⇒ `PageProcessingError('decode-failed')`; ảnh `{0,0}` ⇒ `decode-failed`; **lỗi cấp phát canvas** (`createCanvas` ném) ⇒ `'canvas-failed'`; `draw` ném ⇒ `'canvas-failed'`; **`toJpeg` trả `null`** ⇒ `'encode-failed'`; `toJpeg` ném ⇒ `'encode-failed'`; `toJpeg` **không bao giờ phản hồi** (với `encodeTimeoutMs: 20`) ⇒ `'encode-failed'`, canvas vẫn được `release`; Blob rỗng ⇒ `'encode-failed'`; **`looksBlank()` true ⇒ `'canvas-failed'`** (canvas trống không được lọt vào PDF; một ảnh hoàn toàn đồng nhất cũng bị từ chối với thông báo "ảnh trống hoặc không đọc được", chấp nhận được vì trang trống không có gì để rà soát; các fixture `transparent.png`/`tiny` của Task 3 có chữ/chi tiết nên không đồng nhất); `signal` đã abort từ đầu ⇒ `'aborted'`, **không** gọi `createObjectURL` lẫn `loadImage` (kiểm abort trước khi tạo URL); abort sau khi giải mã ⇒ `'aborted'` và không gọi `toJpeg`; **ở mọi ca lỗi và thành công** `release` được gọi đúng một lần cho mỗi canvas đã tạo, mọi ca đã gọi `createObjectURL` đều gọi `revokeObjectURL`, và `resourceStats` về giá trị ban đầu (`liveCanvases`, `liveObjectUrls`); ngay **giữa** lúc `toJpeg` đang chờ, `resourceStats.liveCanvases === 1` (chứng minh bộ đếm có thật sự đếm).
- [ ] **Test `capabilities` (FAIL trước):** đầy đủ ⇒ `isMultiPageSupported` true; thiếu `File` ⇒ false; thiếu `URL.createObjectURL` ⇒ false; `HTMLCanvasElement.prototype.toBlob` thiếu ⇒ false; `Blob.prototype.arrayBuffer` thiếu ⇒ false; thiếu canvas (`getContext` không có) ⇒ false; scope rỗng `{}` ⇒ không ném, mọi cờ false.
- [ ] Cài đặt; PASS. `createBrowserEnv` không test được trong Node: kiểm ở Task 19 (EXIF 1–8, nền trắng, ảnh lớn, lỗi chèn bằng init-script) và Task 5.
- [ ] Commit.
**Chấp nhận:** mọi nhánh lỗi có mã và dọn dẹp. **Lưu ý:** bộ đếm chứng minh đã nhả tham chiếu, **không** chứng minh hệ điều hành đã thu hồi bộ nhớ.

### Task 12: `pdfLib.ts` và `buildContractPdf.ts` (PDF 1–5 trang)
**Cần trước:** Task 7, 8. **Files:** `…/pages/pdfLib.ts` (`export const loadPdfLib = () => import('pdf-lib')`, điểm nạp động duy nhất), `…/pages/buildContractPdf.ts`, `tests/lib/build-contract-pdf.test.ts`. **Produces:**
```ts
export interface PdfPageInput { jpeg: Blob; size: Size }       // RasterResult thỏa kiểu này
export interface PdfBuildOptions { signal?: AbortSignal; onProgress?: (done: number, total: number) => void; today?: () => string; maxBytes?: number; load?: typeof loadPdfLib }
export async function buildContractPdf(pages: readonly PdfPageInput[], options?: PdfBuildOptions): Promise<File>
```
Nhận **1 đến `MAX_PAGES`** trang (0 trang ⇒ `PdfBuildError('no-pages')`; > 5 ⇒ `'too-many-pages'`). Chính sách "một trang gửi tệp gốc" **không** thuộc hàm này (xem Task 13). Tên `hop-dong-YYYY-MM-DD-<N>-trang.pdf`, `application/pdf`. `PDFDocument.create({ updateMetadata: false })`; trang `[pagePoints(size).width, pagePoints(size).height]`; `embedJpg` (nhận `Uint8Array`/`ArrayBuffer`, **không** nhận `Blob`: dùng `await blob.arrayBuffer()` cho **từng trang rồi bỏ tham chiếu ngay** để không giữ hai bản của mọi trang); `drawImage` phủ kín; không đặt metadata; kiểm `signal` giữa các trang.
- [ ] **Test (FAIL trước, `pdf-lib` thật, JPEG nhỏ hợp lệ là hằng base64 trong test; kiểm bằng phân tích cấu trúc, **không** đếm chuỗi byte):** nạp lại bằng `PDFDocument.load(bytes, { updateMetadata: false })` (không cần `ignoreEncryption` ⇒ không mã hóa); (a) 2 trang `{1950,2600}`, `{2600,1950}` ⇒ `getPageCount() === 2`, `getPage(i).getSize()` lần lượt `975×1300` và `1300×975` **đúng thứ tự**; (b) **1 trang ⇒ thành công**, `getPageCount() === 1` (hợp lệ cho Task 18); (c) metadata: `getTitle/getAuthor/getSubject/getKeywords/getProducer/getCreator/getCreationDate/getModificationDate` đều `undefined`; (d) catalog không có `AcroForm`, `Names`, `OpenAction`, `AA`, `Metadata`, `Outlines`, `JavaScript`; `doc.context.trailerInfo.Encrypt` và `trailerInfo.Info` đều `undefined` (không có Info dict); mỗi trang không có `Rotate`, `Annots`, `AA`; mỗi trang có đúng **một** XObject ảnh với `Filter` `DCTDecode`; (e) tên tệp khớp `/^hop-dong-\d{4}-\d{2}-\d{2}-2-trang\.pdf$/` với `today` cố định `'2026-11-12'`; (f) 0 trang ⇒ `'no-pages'`; 6 trang ⇒ `'too-many-pages'`; (g) `signal` abort từ đầu ⇒ `'aborted'`; abort trong `onProgress(1,2)` ⇒ `'aborted'` và không trả `File`; (h) `maxBytes: 1000` ⇒ `'too-large'`; (i) `onProgress` gọi `(1,2)`,`(2,2)`; (j) `load` tiêm ném lỗi ⇒ `PdfBuildError('failed')`. *(Đối chiếu tên API với typings của `pdf-lib@1.17.1` khi cài đặt.)*
- [ ] Cài đặt; PASS; commit.
**Chấp nhận:** test xanh, PDF phẳng. Lưu ý: ở Task 12 và 19 cùng một thư viện vừa ghi vừa kiểm, nên **bằng chứng độc lập** là probe PyMuPDF + `validate_file` (`PdfReader(strict=True)`) ở Task 2 và 18. **Rủi ro:** metadata mặc định của `pdf-lib`; `save()` không hủy giữa chừng (kết quả bị bỏ nếu đã abort).

### Task 13: `resolveUploadFile.ts` (quyết định tệp gửi)
**Cần trước:** Task 7, 8, 9, 11, 12. **Files:** `…/pages/resolveUploadFile.ts`, `tests/lib/resolve-upload-file.test.ts`. **Produces:**
```ts
export type UploadSource = { kind: 'file'; file: File } | { kind: 'pages'; pages: readonly ContractPage[] }
export interface PrepareDeps { rasterizer: Rasterizer; signal?: AbortSignal; onProgress?: (done: number, total: number) => void }
export async function resolveUploadFile(source: UploadSource, deps: PrepareDeps): Promise<File>
```
Chính sách duy nhất: `file` ⇒ trả đúng tệp đó; `pages` có **1** trang ⇒ **luôn** trả `pages[0].file` (tệp gốc, **giữ nguyên cả EXIF/GPS như luồng ảnh đơn hiện có**; thông báo dữ liệu không được khẳng định rằng ảnh đã được ghép/loại metadata trên máy) — ảnh đơn quá giới hạn bị `startGate` chặn bằng lỗi kiểm tra (Task 17), **không** tự chuyển thành PDF (D-1); **≥ 2** trang ⇒ `rasterize` tuần tự từng trang (`MAX_LONG_EDGE_PX`, `MAX_PIXELS`, `JPEG_QUALITY`) rồi `buildContractPdf`. Lỗi abort từ rasterizer/builder đều thành `PdfBuildError('aborted')`.
- [ ] **Test (FAIL trước):** `kind:'file'` ⇒ `=== ` tệp đầu vào, rasterizer không được gọi; 1 trang ⇒ `=== pages[0].file`, rasterizer không được gọi, **kể cả** khi `sourceSize` là 24 MP hoặc `undefined` (hàm này không kiểm giới hạn; `startGate` làm việc đó); 2 trang ⇒ PDF 2 trang, `rasterize` gọi **tuần tự** (đồng thời tối đa 1) theo thứ tự trang; abort sau trang 1 ⇒ `isAbortError` và trang 2 **không** được rasterize; trang có `problem` (phòng thủ; `startGate` đã chặn từ trước) ⇒ ném `PdfBuildError('failed')`; `rasterize` ném `canvas-failed` ⇒ lỗi được truyền nguyên; `onProgress` `(1,2)`,`(2,2)`.
- [ ] Cài đặt; PASS; commit.
**Chấp nhận (một phần G-REGRESSION):** đường cũ trả đúng đối tượng. **Rủi ro:** retry phụ thuộc danh tính `File`.

### Task 14: Thông báo dữ liệu thử nghiệm và ô xác nhận (G-PRIV)
**Cần trước:** Task 8; D-2. **Files:** `…/pages/dataNotice.ts`, `…/pages/DataNotice.tsx`, `tests/lib/data-notice.test.ts`. **Produces:**
```ts
export type NoticeStatus = 'test-placeholder' | 'approved'
export interface DataNotice { status: NoticeStatus; paragraphs: readonly string[]; acknowledgementLabel: string; policyUrl: string | null }
export const DATA_NOTICE: DataNotice
export function isNoticeReleasable(notice: DataNotice): boolean   // status 'approved' && paragraphs không rỗng && policyUrl là URL https hợp lệ, host không phải example.*/localhost
// DataNotice.tsx: ({ checked: boolean; onChange(v: boolean): void; disabled: boolean }) => JSX
```
`DATA_NOTICE.status = 'test-placeholder'`, `policyUrl = null`; `paragraphs` chỉ là một dòng **nhãn rõ**: "[THỬ NGHIỆM, CHƯA ĐƯỢC DUYỆT] Nội dung thông báo xử lý dữ liệu sẽ do chủ dự án cung cấp." và `acknowledgementLabel` "[THỬ NGHIỆM] Tôi đã đọc thông báo xử lý dữ liệu." Không có khẳng định về lưu trữ, bảo mật, chia sẻ hay xóa; không liên kết khi `policyUrl` null. Component: `<label>` + `<input type="checkbox">` **không tích sẵn**, vùng bấm ≥ 44 px; khi `status !== 'approved'` luôn hiện nhãn thử nghiệm (không thể phát hành mà không ai thấy).
- [ ] **Test (FAIL trước):** `isNoticeReleasable` false với `status:'test-placeholder'`, hoặc `policyUrl` là `null`, `''`, `http://x`, `javascript:alert(1)`, `data:text/html,x`, `https://example.org/p` (host ví dụ), `https://localhost/p`; true với `approved` + `https://policy.safenest.test/p` (URL **giả chỉ dùng trong test**) + paragraphs không rỗng; **tripwire:** `DATA_NOTICE` hiện tại (placeholder) không khớp `/mã hóa|bảo mật tuyệt đối|không (bao giờ )?chia sẻ|tuân thủ|GDPR|sẽ bị xóa|lưu trong \d|an toàn tuyệt đối/i`; **cổng phát hành (chỉ chạy khi `RELEASE_GATE=1`, ngược lại `skip`):** `isNoticeReleasable(DATA_NOTICE)` phải true.
- [ ] Cài đặt; PASS (cổng phát hành `skip` mặc định); commit.
**Chấp nhận:** `G-PRIV` vẫn **BLOCKED** cho tới khi owner giao văn bản + URL; khi đó thay `DATA_NOTICE` trong **một commit riêng** `docs(copy): approved data notice` chỉ chứa nội dung owner cung cấp rồi chạy `RELEASE_GATE=1 node --test …/data-notice.test.ts`. Không bịa nội dung/URL; không trỏ tới `DATA_RETENTION.md`. `RELEASE_GATE=1` là kiểm tra **thủ công** (CI hiện chỉ chạy eslint) và chỉ là bản ghi của chính owner; nó không phải rào chắn tự động.

### Task 15: `pageMessages.ts` (thông điệp)
**Cần trước:** Task 8, 9. **Files:** `…/pages/pageMessages.ts`, `tests/lib/page-messages.test.ts`. **Produces:**
```ts
export const PAGE_PROBLEM_TEXT: Record<PageProblem, string>
export const START_BLOCK_TEXT: Record<StartBlock, string>           // lý do không bắt đầu được (chưa chọn, trang lỗi, thumbnail chưa xong, chưa xác nhận)
export const PROCESSING_ERROR_TEXT: Record<Exclude<PageProcessingCode, 'aborted'>, string>
export const PDF_BUILD_ERROR_TEXT: Record<Exclude<PdfBuildErrorCode, 'aborted'>, string>
export function notAddedText(names: readonly string[]): string      // nêu tên từng tệp chưa thêm và lý do "tối đa 5 trang"
export const UNSUPPORTED_MULTI_PAGE_TEXT: string                     // trình duyệt thiếu canvas/toBlob/File/URL: "Trình duyệt này chưa hỗ trợ ghép nhiều trang. Bạn vẫn có thể tải lên một tệp PDF hoặc một ảnh."
export const CAPACITY_FULL_TEXT: string                              // "Đã đủ 5 trang. Xóa một trang để thêm trang khác."
export function moveAnnouncement(position: number, total: number): string
export const PREPARE_SETTLING_TEXT: string                           // nhãn nút bắt đầu khi run đã hủy nhưng chưa dừng hẳn: "Đang dừng…"
export const PREPARE_CANCELLED_TEXT: string                          // "Đã dừng tạo PDF. Các trang vẫn được giữ."
export const UPLOAD_AMBIGUITY_NOTE: string                           // nhắc kiểm tra mục Hợp đồng trước khi thử lại; không tuyên bố đúng một lần
```
- [ ] **Test (FAIL trước):** mọi khóa của các `Record` (gồm `START_BLOCK_TEXT`) có chuỗi không rỗng; `PAGE_PROBLEM_TEXT['unsupported-type']` nhắc rõ "HEIC" và cách khắc phục chung (chọn ảnh JPG/PNG hoặc đổi cài đặt máy ảnh sang định dạng tương thích nhất), không nêu tên menu của một hệ điều hành cụ thể; `UNSUPPORTED_MULTI_PAGE_TEXT` nhắc rằng PDF/ảnh đơn vẫn dùng được; `notAddedText(['a.jpg','b.jpg'])` chứa cả hai tên; không chuỗi nào khớp `/đúng một lần|chắc chắn|đảm bảo|không bao giờ trùng|an toàn tuyệt đối/i`; `UPLOAD_AMBIGUITY_NOTE` chứa "Hợp đồng" và "kiểm tra"; `moveAnnouncement(1,3)` chứa "1" và "3"; `CAPACITY_FULL_TEXT` chứa "5".
- [ ] Cài đặt; PASS; commit.
**Chấp nhận:** không có tuyên bố exactly-once.

### Task 16: `useContractPages.ts`, `PageList.tsx`, `pages.css`
**Cần trước:** Task 9, 10, 11, 13, 15. **Files:** `…/pages/useContractPages.ts`, `…/pages/PageList.tsx`, `…/pages/pages.css`; thêm `MultiPageControls` vào `types.ts`. **Produces:**
```ts
export interface MultiPageControls { supported: boolean; pages: readonly ContractPage[]; notAdded: readonly NotAddedFile[]; thumbnails: ReadonlyMap<string, string>; atCapacity: boolean;
  onAddFiles(files: File[]): void; onRemove(id: string): void; onMove(id: string, direction: 'up' | 'down'): void; onDismissNotAdded(): void; onClear(): void }
export function useContractPages(): { controls: MultiPageControls; state: PagesState; cache: PreparedCache; signature: string; pending: number }
```
- [ ] **Bước 1 (test trước, thêm vào `pages-state.test.ts`):** mọi `add`/`remove`/`move`/`clear` làm `pagesSignature` đổi (kể cả chuỗi thao tác); `controls.atCapacity` lấy từ `isAtCapacity(state)` (Task 9). Phần React kiểm ở Task 19.
- [ ] **Bước 2:** hook tạo thumbnail (cạnh dài ≈ 320 px) **tuần tự một hàng đợi**, mỗi lần qua `rasterizer.rasterize` (một lần giải mã), có `AbortController` hủy khi xóa/unmount; hook cung cấp `pending: number` (số thumbnail chưa xong). Khi dựng lại hàng đợi, `pending` được đặt lại đúng bằng số trang chưa có thumbnail, và mỗi kết quả chỉ được `patch` nếu `signal` của hàng đợi sinh ra nó chưa abort và trang còn tồn tại (kết quả của hàng đợi đã hủy bị bỏ). **Hiệu ứng phải idempotent dưới `React.StrictMode`** (`main.tsx` bọc cả app; dev server và mọi browser check chạy StrictMode): URL thumbnail do một `useRef<Map<id,string>>` sở hữu; cleanup thu hồi **và xóa** toàn bộ URL, hủy hàng đợi; phần thân effect **dựng lại** hàng đợi cho mọi trang chưa có thumbnail; state thumbnails được suy ra từ ref chứ không giữ URL đã thu hồi; gắn `sourceSize`, cờ `low-resolution` (`isLowResolution`); lỗi giải mã ⇒ `problem:'decode-failed'`; **thu hồi** URL khi xóa/clear/unmount; không ghi vào bất kỳ kho lưu trữ nào; cập nhật `resourceStats.liveObjectUrls`.
- [ ] **Bước 2b:** `useContractPages` đọc `isMultiPageSupported(detectBrowserFeatures())` một lần và đưa ra `controls.supported: boolean` (thêm vào `MultiPageControls`). **Việc ẩn điều khiển và hiện `UNSUPPORTED_MULTI_PAGE_TEXT` thuộc Task 17** (`ContractReview.tsx`). Bộ chọn không cho chọn nhiều (mỗi lần một tệp) vẫn dùng được bằng cách thêm lần lượt.
- [ ] **Bước 3:** `PageList.tsx`: mỗi dòng có thumbnail (`alt` rỗng, nhãn "Trang k"), cờ cảnh báo bằng chữ; nút lên/xuống/xóa ≥ 44 px có `aria-label` ("Chuyển trang 2 lên trước"…); "Xem lớn" mở ảnh trong tab như `previewFile` cũ; vùng `role="status"` luôn có mặt công bố `moveAnnouncement`; thông báo `notAdded` là `role="alert"`, **không tự biến mất**, có nút "Đã hiểu"; sau khi xóa, focus sang dòng kế (hoặc nút thêm); "Chọn nhiều ảnh" (`multiple`, `accept="image/jpeg,image/png"`) và "Chụp từng trang" (`capture="environment"`); **khi `atCapacity` cả hai điều khiển thêm bị `disabled` kèm `CAPACITY_FULL_TEXT` hiển thị bên cạnh**; chọn xong/hủy camera mà không có tệp ⇒ không đổi trạng thái.
- [ ] **Bước 4:** `npm run lint` + `npx tsc -b`; commit `feat(frontend): page list UI and hook`.
**Chấp nhận:** lint/tsc sạch; hành vi UI kiểm ở Task 19. **Rủi ro:** rò URL, mất focus, vùng bấm nhỏ, hàng đợi thumbnail làm nặng bộ nhớ.

### Task 17: Tích hợp vào `ContractReview` và `ContractReviewFlow`
**Cần trước:** Task 10, 13, 14, 15, 16; D-1, D-2. Người dùng ở bản xem trước phát triển không bị ảnh hưởng. **Nút Back của Android:** `App.tsx` đã có listener `popstate` (`handleHistoryChange`) đổi màn hình và làm `ContractReviewFlow` unmount; cleanup unmount gọi `guard.cancel()` nên chuẩn bị bị hủy và không upload (kiểm ở Task 19(20)). **Files:** sửa `ContractReview.tsx`, `ContractReviewFlow.tsx`, `tests/browser/contract-review-flow.check.js` (+ check khác nếu `grep` thấy); tạo `…/pages/startGate.ts`, `tests/lib/start-gate.test.ts`. **Produces:**
```ts
// StartBlock được khai báo trong types.ts (Task 9)
export function startGate(input: { mode: 'file' | 'pages'; hasFile: boolean; pages: readonly ContractPage[]; pending: number; acknowledged: boolean }): { allowed: true } | { allowed: false; reason: StartBlock }
```
- [ ] **Test `startGate` (FAIL trước):** `mode:'file'` có tệp + đã tích ⇒ allowed; chưa tích ⇒ `not-acknowledged`; không tệp ⇒ `nothing-selected`; `mode:'pages'` 0 trang ⇒ `nothing-selected`; có trang `problem` ⇒ `page-problem`; `pending > 0` ⇒ `thumbnails-pending` (thumbnail còn chạy thì chưa được bắt đầu, để không giải mã chồng lên bước tạo PDF); **đúng 1 trang và `!canSendOriginalImage(file, sourceSize)` (> 20 MiB hoặc > 20 Mpx, hoặc `sourceSize` chưa biết) ⇒ `single-image-too-large`** (lỗi kiểm tra như luồng ảnh đơn; người dùng chọn ảnh khác hoặc thêm trang để ghép PDF); 2 trang trở lên không bị lý do này chặn; 1 trang hợp lệ + đã tích ⇒ allowed; chưa tích ⇒ `not-acknowledged`.
- [ ] **Cài đặt `ContractReview`:** khi `multi.supported === false` ẩn "Chọn nhiều ảnh"/"Chụp từng trang" và hiện `UNSUPPORTED_MULTI_PAGE_TEXT` (đường "Chọn tệp", kéo-thả, ảnh đơn **không bị ảnh hưởng**; nút "Chụp ảnh" cũ vẫn là lối vào duy nhất cho camera một ảnh trong trường hợp này); giữ nguyên "Chọn tệp", kéo-thả, `validateFile`, thẻ "Tệp đã chọn"; thêm prop tùy chọn `multi?: MultiPageControls`, `acknowledged`, `onAcknowledgedChange`, `blockReason?: StartBlock`, `preparing?: { done: number; total: number }`, `onCancelPrepare?`, `prepareMessage?`; hiển thị `PageList` + `DataNotice`; lỗi "chưa xác nhận" là `role="alert"`. Nút "Chụp ảnh" cũ thành "Chụp từng trang" (D-1). Chọn tệp cũ khi đang có trang ⇒ `window.confirm('Thay thế các trang đã chọn?')`; thêm trang khi có `selectedFile` ⇒ hỏi tương tự; hai nguồn không bao giờ cùng tồn tại.
- [ ] **Cài đặt `ContractReviewFlow` — quy trình chuẩn bị bất đồng bộ (bắt buộc đúng thứ tự):** `guard` tạo bằng `useRef` khởi tạo lười (không singleton mô-đun). (1) `onStart`: `startGate`; nếu `pages`: `const run = guard.begin(signature)`; `run === null` (đã có run, kể cả run vừa bị hủy chưa dừng hẳn) ⇒ **thoát**; `setPreparing({done:0,total:N})`; chuyển focus tới nút "Dừng tạo PDF". (2) `try { const found = cache.get(signature); const file = found ?? await resolveUploadFile(source, { rasterizer, signal: run.signal, onProgress: (d, t) => { if (!run.signal.aborted) setPreparing({ done: d, total: t }) } })`. (3) **Một điểm `claim` duy nhất, kể cả khi trúng cache (không có `await`):** `claimed = run.claim()` (biến cục bộ); `if (!claimed) return` (im lặng: run cũ không đụng tới state, cache hay mạng); `cache.set(signature, file)`; **`setPreparing(null)`**; rồi **`void live.start(file)` (KHÔNG `await`: `live.start` tự xử lý lỗi của nó; nếu `await`, `begin()` sẽ bị chặn suốt thời gian upload)**, nên `finally` chạy ngay và `guard.busy` về false. (4) `catch (e)`: `if (isAbortError(e) || (!claimed && !run.claim())) return` (lỗi ném **sau** `claim` vẫn được báo, không bị nuốt); `setPreparing(null)`; hiển thị `PROCESSING_ERROR_TEXT`/`PDF_BUILD_ERROR_TEXT`, **không gọi mạng**, giữ danh sách, focus về nút bắt đầu. (5) `finally { run.end() }` (đặt `settling` về false). **Mọi đường hủy chủ động** dùng một hàm `stopPreparing()`: `const wasBusy = guard.busy; guard.cancel(); setPreparing(null); if (wasBusy) setSettling(true)` (**chỉ** đặt `settling` khi thật sự có run đang chạy, nếu không `settling` kẹt true; `settling` chỉ được tắt trong `finally` của run) và `PREPARE_CANCELLED_TEXT` nếu do người dùng/ẩn trang: nút "Dừng tạo PDF", `onBack`/rời màn hình/`live.reset()` (kèm xóa `cache`, reset `acknowledged`), **cleanup unmount chỉ gọi `guard.cancel()`** (không setState; cũng an toàn với StrictMode mount→cleanup→mount), `pagehide`, và **`visibilitychange` sang hidden khi đang chuẩn bị** (app xuống nền: iOS hoặc Android khi mở ứng dụng khác/khóa màn hình ⇒ hủy; người dùng bấm bắt đầu lại; ẩn trang trong lúc **thêm ảnh/qua camera** không phải chuẩn bị nên không hủy gì; **sau khi đã `claim` và upload bắt đầu thì ẩn trang không hủy gì**, như hành vi hiện có). Trong lúc `settling` (run đã hủy nhưng công việc chưa dừng) nút bắt đầu bị vô hiệu với nhãn "Đang dừng…". Khi `preparing` hoặc `settling`, mọi điều khiển trang và nút bắt đầu bị vô hiệu. Bấm Quay lại khi còn trang ⇒ `window.confirm('Bỏ các trang đã chọn?')` (spec mục 8). Sửa danh sách/đổi nguồn ⇒ reset lỗi và `uploadStopped` như `onSelectedFileChange` hiện có (và `live.reset()` nếu đang ở trạng thái lỗi). `UPLOAD_AMBIGUITY_NOTE` dưới lỗi **chỉ ở chế độ nhiều trang**. "Dừng tạo PDF" chỉ khi `preparing`; "Hủy tải lên" chỉ khi upload; **không có "Hủy review"**; `DataNotice` và `startGate` chỉ áp dụng ở luồng thật (`liveStart` có mặt), không ở bản xem trước phát triển.
- [ ] **Cập nhật các browser check hiện có chạm màn upload** (nếu không, "13/13 hiện có" không thể đạt vì D-2): `tests/browser/contract-review-flow.check.js` (và mọi check khác tìm thấy bằng `grep "Bắt đầu rà soát\|input\[type=file\]\|label:has"`) phải tích ô xác nhận trước khi bấm bắt đầu; **"Chọn tệp" phải vẫn là `input[type=file]` đầu tiên trong DOM** (check cũ dùng `.first()`); đo mục tiêu bấm 44 px trên các `label:has(input[type=file])` mới.
- [ ] **Chạy:** unit `start-gate` PASS; `npm run lint`; `npx tsc -b`; `npm run build`; thử bằng dev server.
- [ ] Commit `feat(frontend): multi-page contract input in the review flow`.
**Chấp nhận:** `git diff` không chạm `useLiveReview.ts`, `reviewApi.ts`; đường cũ chỉ đổi ở ô xác nhận (D-2). **Rủi ro:** kết quả cũ gọi upload (kiểm ở Task 19), mất focus, văn bản pháp lý.

---

# PHASE 2 — Kiểm chứng

### Task 18: Tương thích backend bằng module thật (G-PDF)
**Cần trước:** Task 3 (fixtures), 6, 12. **Files:** `tests/compat/emit-sample-pdfs.test.ts`, `tests/compat/backend_pdf_probe.py`.
- [ ] **Test:** `emit-sample-pdfs.test.ts` chỉ chạy khi có `PDF_COMPAT_OUT`: dùng `buildContractPdf` thật và ảnh fixtures để ghi các ca **1, 2, 5 trang** và biên 5,5 Mpx (sản phẩm chỉ sinh PDF 1 trang cho ảnh đơn vượt giới hạn gốc, xem Task 13); không có biến ⇒ `skip` có thông báo.
- [ ] **Chạy:** `PDF_COMPAT_OUT=<tmp> node --test --experimental-strip-types tests/compat/emit-sample-pdfs.test.ts`; rồi từ `backend`: `PDF_COMPAT_IN=<tmp> PYTHON_DOTENV_DISABLED=1 E:\project\safenest-ai\backend\.venv\Scripts\python.exe -I <đường dẫn tới frontend>/tests/compat/backend_pdf_probe.py`. **Kỳ vọng:** như Task 2 (gồm kiểm cấu trúc PyMuPDF: số trang = số ảnh, không đối tượng cấm, metadata trống).
- [ ] Commit; ghi đầu ra vào PR. **Chấp nhận:** đủ bằng chứng để owner xem xét chuyển **G-PDF** sang PASSED (sau review độc lập).

### Task 19: Kiểm tra trình duyệt cho tính năng (Chromium, mock mọi request)
**Cần trước:** Task 17, fixtures. **Files:** `tests/browser/multi-page-input.check.js` (sao chép phần mock đăng nhập/API từ `fullscreen.check.js`). **Cách thu thập (vì `run-code` không có `require`/`fs`/`crypto` của Node, nhưng có `Buffer` và `setInputFiles` nhận `{name, mimeType, buffer}`):** `page.addInitScript` bọc `fetch` ghi lại với mỗi `FormData` có `file`: `{url, method, fileName, fileType, fileSize, sha256}` (SHA-256 tính **trong trang** bằng `crypto.subtle`) vào `window.__uploads`, và lưu bản base64 của tệp PDF; `page.route` ghi `Content-Type` multipart, số phần `Content-Disposition`, tên trường. Phân tích PDF: `page.evaluate` nạp `loadPdfLib` từ `/src/features/contract-review/pages/pdfLib.ts` **sau** khi đã khẳng định chưa có request tới chunk `pdf-lib`, rồi dùng cùng bộ kiểm cấu trúc như Task 12(a)(c)(d) trên byte đã bắt.
- [ ] **Viết trước (FAIL):** (1) `setInputFiles` 3 ảnh vào "Chọn nhiều ảnh" ⇒ 3 dòng đúng thứ tự; (2) **sức chứa:** chụp liên tiếp 5 lần ⇒ 5 dòng, **cả hai điều khiển thêm `disabled`** và hiện `CAPACITY_FULL_TEXT`; (3) **vượt chỗ:** có 3 trang rồi chọn 4 tệp ⇒ thêm 2, alert nêu **tên đúng 2 tệp** còn lại, không tự biến mất cho tới "Đã hiểu"; hai lần vượt liên tiếp ⇒ alert tích lũy cả hai; (4) đổi chỗ/xóa ⇒ vùng `role="status"` công bố đúng, thứ tự cuối khớp; hai tệp cùng tên/kích thước/ngày ⇒ **cả hai** có mặt; (5) `corrupt.jpg`, `fake.heic` ⇒ trang lỗi nêu tên, nút bắt đầu bị khóa tới khi xóa; (6) chưa tích ô xác nhận ⇒ 0 request; tích ⇒ chạy; (7) **upload:** đúng 1 `POST /api/v1/contracts`, multipart có **một** phần tên `file`, `application/pdf`, tên khớp mẫu; **phân tích cấu trúc** PDF bắt được: số trang = số ảnh, kích thước trang = px/2 theo thứ tự, không đối tượng cấm, metadata trống; không có request thừa; **chưa có request tới chunk `pdf-lib` trước khi bấm bắt đầu**; (8) 1 trang ⇒ tệp gửi có SHA-256 bằng tệp gốc; (9) **chặn đua:** (a) bấm bắt đầu hai lần liền ⇒ đúng một lần chuẩn bị/một upload; (b) hủy giữa chừng bằng "Dừng tạo PDF" (**xác định, không dựa vào độ chậm của ảnh:** init-script cung cấp `window.__hold` làm `toBlob` chờ một promise do test giải phóng) ⇒ 0 request, danh sách giữ nguyên, `PREPARE_CANCELLED_TEXT`; (c) **điều hướng/rời màn hình** (Quay lại; test phải chấp nhận hộp thoại `window.confirm` bằng `page.on('dialog', d => d.accept())`) trong lúc chuẩn bị, chờ cho chuẩn bị chạy xong ⇒ **vẫn 0 request upload**; (d) **unmount** (đổi tab ứng dụng) tương tự; (e) bắn `pagehide` rồi `pageshow` ⇒ chuẩn bị bị hủy, 0 upload, trang giữ nguyên; (f) bắn `visibilitychange` sang hidden khi đang chuẩn bị ⇒ chuẩn bị bị **hủy**, 0 upload, danh sách giữ nguyên, bấm bắt đầu lại thành công; bắn `visibilitychange` hidden **sau khi upload đã bắt đầu** ⇒ không hủy; (g) khi đang chuẩn bị, điều khiển trang bị vô hiệu; **xoay/đổi kích thước viewport trong lúc chuẩn bị không hủy và không gây lỗi**; **sau khi chuẩn bị xong và upload bắt đầu, không còn nút "Dừng tạo PDF" và `preparing` đã tắt; khi review lỗi, điều khiển bật lại**; (h) **hủy rồi bấm bắt đầu ngay** ⇒ nút bắt đầu bị vô hiệu ("Đang dừng…") cho tới khi run cũ dừng hẳn, không có hai lần giải mã chồng nhau; (i) callback tiến độ muộn của run đã hủy không làm hiện lại "Đang tạo PDF…"; (10) **lỗi chèn bằng init-script** (`window.__fail`): `getContext` trả `null`/ném ⇒ thông điệp canvas, **0 upload**, danh sách giữ nguyên; `HTMLCanvasElement.prototype.toBlob` gọi callback `null` ⇒ thông điệp mã hóa; ném ⇒ tương tự; ảnh hỏng ⇒ thông điệp giải mã; sau mỗi lỗi nút bắt đầu bật lại và **gỡ lỗi rồi thử lại thành công**; `resourceStats` về giá trị ban đầu sau mỗi lỗi; (11) **retry:** lỗi mạng giả lập ở upload ⇒ thử lại gửi **cùng SHA-256 và tên tệp**; sửa danh sách ⇒ tệp mới; có hiển thị `UPLOAD_AMBIGUITY_NOTE`; (12) **không ghi lưu trữ:** `localStorage`/`sessionStorage`/IndexedDB/`caches` không chứa dữ liệu ảnh sau cả kịch bản; `resourceStats` = 0 sau khi xóa/rời; (13) rasterizer thật qua `import('/src/features/contract-review/pages/rasterizer.ts')`: EXIF 1–8 (chữ "TOP-LEFT" đúng chỗ), `transparent.png` pixel (0,0) trắng, `huge` ≤ 2600 px; (14) 320/375/390/430 px và 200% zoom (160–215 px): không tràn ngang, mục tiêu bấm ≥ 44 px; (15) **thumbnail hiển thị dưới StrictMode** (`img.complete && naturalWidth > 0`) ngay sau khi thêm và sau khi chuyển tab ứng dụng rồi quay lại; (16) `startGate`: nút bắt đầu bị khóa khi thumbnail còn chạy (`window.__hold` giữ hàng đợi); (18) **thiếu khả năng:** init-script xóa `HTMLCanvasElement.prototype.toBlob` ⇒ không có điều khiển nhiều trang, hiện `UNSUPPORTED_MULTI_PAGE_TEXT`, "Chọn tệp" gửi PDF/JPEG/PNG với SHA-256 bằng tệp gốc; (19) **bộ chọn kiểu Android:** `setInputFiles` với `{name:'IMG_1.jpg', mimeType:''}` ⇒ được nhận; `{name:'IMG_2.heic'}` ⇒ trang lỗi nêu "HEIC"; chọn **một** tệp trên input `multiple` rồi thêm lần nữa vẫn đủ; (20) **tải lại sau camera:** `page.reload()` khi đang có trang ⇒ màn hình rỗng sạch, không lỗi console, không dữ liệu ảnh trong kho lưu trữ; `history.back()` khi đang chuẩn bị ⇒ 0 upload (nút Back của Android); (21) **trường hợp xấu nhất:** 5 ảnh 12 MP khó nén (sinh bằng `--worst-case`) ⇒ **một trong hai** kết quả được chấp nhận: (a) PDF hợp lệ **≤ 20 MiB**, phân tích cấu trúc đạt, 5 trang đúng thứ tự; hoặc (b) lỗi rõ ràng `too-large` (thông điệp an toàn), **0 request upload**, danh sách trang giữ nguyên; trong cả hai trường hợp `resourceStats` về 0; ghi lại kết quả thực tế (kích thước PDF) làm số liệu; (17) 1 ảnh 24 MP chọn riêng ⇒ **nút bắt đầu bị khóa và hiện lỗi kiểm tra `single-image-too-large`, 0 request** (không tự chuyển thành PDF); ảnh 12 MP chọn riêng ⇒ tệp gốc (SHA-256 bằng nhau).
- [ ] Chạy đến xanh; commit `test(frontend): multi-page input browser check`.
**Chấp nhận:** 0 thất bại. **Giới hạn:** chạy trên Chromium (hồ sơ desktop và hồ sơ di động giả lập, ví dụ Pixel) và **WebKit nếu D-8 cho phép** (`playwright-cli install-browser webkit`; giả lập iPhone); nếu không ghi "chưa kiểm chứng WebKit". Đây **chỉ là giả lập**: không được ghi PASS cho Android/iOS thật dựa trên đây. Có thể thêm giới hạn CPU qua CDP để mô phỏng máy yếu (tùy chọn). Sự kiện nền/trước chỉ được **giả lập**: hành vi thật trên iOS kiểm ở Task 22.

### Task 20: Tương thích đường cũ (G-REGRESSION)
**Cần trước:** Task 17. **Files:** `tests/browser/legacy-upload.check.js` (cùng cách thu thập như Task 19).
- [ ] **Viết trước:** tải PDF, JPEG, PNG bằng "Chọn tệp" và kéo-thả; tích ô xác nhận; khẳng định SHA-256 của `file` bắt được **bằng** SHA-256 tệp gốc (tính trong trang), `fileName`, `fileType` giống hệt, **một** phần multipart, không tiêu đề thêm ngoài `Authorization` thường lệ, **không có request tới chunk `pdf-lib`**, luồng tạo review/poll như cũ (`Idempotency-Key` UUID v4).
- [ ] **Đối chứng:** chạy cùng kịch bản trên `f833501` (worktree riêng, lệnh git đơn giản) **trừ** bước tích ô xác nhận; so sánh cấu trúc request hai bên.
- [ ] Commit. **Chấp nhận:** giống hệt. G-REGRESSION chỉ PASS khi Task 21 cũng xanh.

### Task 21: Hồi quy đầy đủ, khả dụng và bundle
**Cần trước:** Task 19, 20.
- [ ] Chạy toàn bộ: unit (168 hiện có + mới), `npm run lint`, `npx tsc -b`, `npm run build`, **tất cả** `tests/browser/*.check.js` trên Chromium (13 hiện có + 2 mới) **và, nếu D-8 cho phép, các check liên quan trên WebKit**; `saferoom.check.js` cần server 5181 với `VITE_ENABLE_FRONTEND_PREVIEW=true`). Ghi số liệu thật.
- [ ] Bundle: chunk đầu so với đối chứng Task 1 **không tăng** (±1%); chunk `pdf-lib` tách riêng.
- [ ] Khả dụng: thứ tự tab, nhãn, focus sau xóa/đổi chỗ, `role=status/alert`, 320–430 px, zoom 200%, giảm chuyển động; ảnh trước/sau.
**Chấp nhận:** không thất bại mới; ghi rõ mọi mục chưa chạy.

### Task 22: QA thiết bị di động thật (G-MOBILE — **chỉ owner**, bắt buộc trước merge sản xuất)

**Cần trước:** Task 21; bản chạy trên thiết bị (staging/HTTPS do owner chỉ định). **Tạo** `docs/superpowers/specs/2026-11-12-multi-page-contract-input-mobile-qa.md` làm bản ghi bằng chứng.
- [ ] **Ma trận thiết bị (bản ghi):** mỗi dòng: nền tảng, kiểu máy, OS + phiên bản, trình duyệt + phiên bản, RAM nếu biết, ngày thử, người thử. **Bắt buộc:** ≥ 1 thiết bị Android Chrome thật **và** ≥ 1 iOS Safari thật. Tùy chọn: Samsung Internet, iOS Chrome, máy cấu hình thấp. Desktop Chrome/Edge chỉ để hồi quy (đã có Task 19/21).
- [ ] **Dữ liệu thử (tổng hợp, không hợp đồng thật):** 5 trang **trường hợp xấu nhất** (5 × 12 MP; 5 × 48 MP nếu máy chụp được), ảnh quá lớn (fixtures 48/108 MP, để kiểm **xử lý có giới hạn và thất bại nhẹ nhàng**, không phải bảo đảm thành công), tệp hỏng, HEIC/HEIF, ảnh `type` rỗng nếu bộ chọn trả về; mô phỏng thiếu bộ nhớ bằng máy yếu hoặc mở nhiều ứng dụng nếu có (ghi rõ nếu không thực hiện được).
- [ ] **Mỗi thiết bị chạy 10 hạng mục, ghi PASS/FAIL/NOT-TESTED + bằng chứng (ảnh chụp màn hình/ghi hình không chứa dữ liệu nhạy cảm, hoặc ghi chú quan sát) + trường hợp không hỗ trợ đã gặp:**
  - **M1** chọn nhiều ảnh từ thư viện (số ảnh chọn được; bộ chọn chỉ cho một ảnh thì thêm lần lượt vẫn đủ);
  - **M2** chụp tuần tự bằng camera (mỗi lần một ảnh) và **quay lại ứng dụng**; Android: ghi nhận tab có bị tải lại/hủy không và trạng thái sau đó;
  - **M3** EXIF dọc/ngang đúng chiều trong PDF; ảnh giải mã được; ảnh 48/108 MP được hạ cỡ hoặc bị từ chối/báo lỗi nhẹ nhàng (thành công không bắt buộc trên máy ít bộ nhớ), **không** crash tab không giải thích được;
  - **M4** JPEG/PNG hoạt động; HEIC/HEIF hiện lỗi từng trang nêu rõ HEIC, không treo;
  - **M5** xem trước, đổi thứ tự (nút lên/xuống), xóa, thêm trang, chọn vượt chỗ (alert nêu tên tệp thừa), đủ 5 trang khóa điều khiển thêm;
  - **M6** tạo PDF 5 trang trường hợp xấu nhất **3 lần liên tiếp**: mỗi lần **hoặc** ra PDF hợp lệ trong giới hạn **hoặc** báo lỗi rõ ràng và không upload; ảnh 48/108 MP: xử lý có giới hạn (bị hạ cỡ hoặc bị từ chối/báo lỗi nhẹ nhàng), **không** yêu cầu luôn thành công trên máy ít bộ nhớ. **Hành vi an toàn quan sát được (bắt buộc):** không tải lại/crash tab không giải thích được, giao diện vẫn dùng được, không upload ngoài ý muốn, bộ đếm tài nguyên về 0 (chỉ chứng minh nhả tham chiếu). **Đo bộ nhớ bằng công cụ (tùy chọn):** Web Inspector/Chrome remote debugging/`adb`, ghi giới hạn nếu không có;
  - **M7** đưa trình duyệt xuống nền/khóa màn hình giữa lúc tạo PDF rồi quay lại ⇒ chuẩn bị bị hủy, không upload ngoài ý muốn; sau khi upload bắt đầu thì không hủy;
  - **M8** hủy tạo PDF; hủy upload; tắt mạng giữa upload rồi thử lại (**ghi nhận nếu có hợp đồng trùng**, vì upload không idempotent); một hợp đồng, một review (kiểm trong mục Hợp đồng); PDF đơn và ảnh đơn vẫn gửi bình thường;
  - **M9** bố cục (không tràn ngang, 320–430 px, chữ lớn/zoom), vùng bấm ≥ 44 px, trợ năng cơ bản (đọc màn hình, thứ tự focus), thao tác cảm ứng;
  - **M10** khả năng/đầu vào không hỗ trợ được xử lý nhẹ nhàng **trên thiết bị**: từ chối quyền camera, hủy bộ chọn/camera (không đổi trạng thái, không lỗi), tệp không hỗ trợ (HEIC/HEIF, hỏng), xoay màn hình trong lúc thêm/tạo PDF; còn nhánh "trình duyệt thiếu canvas/`toBlob`/`File`/`URL`" được chứng minh bằng test tự động (Task 11, 19(18)) và ghi vào bản ghi như **bằng chứng tự động** (không phải thiết bị). Nếu không thử được trên thiết bị ⇒ NOT-TESTED ⇒ nền tảng không PASS.
- [ ] Agent chỉ ghi kết quả; **không tự đánh dấu PASS**. Bộ đếm = 0 và "không crash" **không** được trình bày như bằng chứng bộ nhớ đã thu hồi.
- [ ] **Trạng thái nền tảng:** mỗi nền tảng ghi PASS/FAIL/UNVERIFIED; nếu chỉ một nền tảng chính đã thử, nền tảng còn lại **UNVERIFIED** và báo cáo như vậy trong PR (không dùng cụm "tương thích cả Android và iOS").
**Chấp nhận:** owner ghi **PASS** M1–M10 (không còn NOT-TESTED) trên **cả hai** nền tảng chính; chỉ **phép đo bằng công cụ** (Mac/USB) và **thiết bị phụ** được phép bỏ (ghi giới hạn/UNVERIFIED). Thiếu thiết bị chính ⇒ G-MOBILE giữ BLOCKED, không merge sản xuất. Trượt ⇒ quay lại Task 11/16/17.

### Task 23: Review độc lập và sửa
- [ ] Dispatch reviewer độc lập (fresh agent) kiểm: bất biến đường cũ (`git diff` không chạm `useLiveReview.ts`, `reviewApi.ts`, `backend/**`, `docs/api/**`); đường kết quả cũ không bao giờ tới `live.start`; rò dữ liệu/kho lưu trữ/URL; ngữ nghĩa hủy/retry; tuyên bố riêng tư không căn cứ; PDF/metadata; tính đúng của test (không vô nghĩa); khả dụng; **không có hành vi hoặc tuyên bố chỉ đúng cho iPhone/Chrome mà thiếu kiểm chứng nền tảng khác**. Sửa **mọi P0/P1** có test; ghi P2/P3 vào PR. Chạy lại Task 21 sau khi sửa.
**Chấp nhận:** "P0/P1 remaining: none".

### Task 24: Tài liệu và chuẩn bị Draft PR (không push khi chưa được phép)
- [ ] Cập nhật `docs/frontend/FRONTEND_GUIDE.md` (luồng nhiều trang, giới hạn, **API không đổi**) và báo cáo Phase 0 với kết quả cuối; nếu owner duyệt D-6, tạo **commit tài liệu riêng** sửa spec 5.D/tiêu chí 6; tạo `PR_BODY.md` theo `.github/pull_request_template.md`: bảng cổng với trạng thái thật, **bảng trạng thái từng nền tảng (Android Chrome, iOS Safari, Samsung Internet, iOS Chrome, Desktop) PASS/FAIL/UNVERIFIED kèm kiểu máy và phiên bản**, bằng chứng test, giới hạn WebKit/thiết bị, hạn chế upload không idempotent, mục chưa kiểm chứng.
- [ ] **Kiểm tra cổng phát hành:** chạy `RELEASE_GATE=1 node --test --experimental-strip-types tests/lib/data-notice.test.ts`; **FAIL ⇒ G-PRIV còn BLOCKED ⇒ PR giữ Draft, không merge sản xuất**. Ghi kết quả vào PR.
- [ ] Không merge vào nhánh sản xuất (`main`) khi còn cổng BLOCKED; theo D-7, **PR giữ Draft** (không merge vào `dev`) cho tới khi G-PRIV PASS hoặc owner duyệt riêng một cờ tắt tính năng đã kiểm chứng. Push thường (không force) **chỉ** khi owner cho phép.

---

## Tự rà soát

- **Phủ spec và góp ý:** bảng "Những thay đổi so với bản trước" ánh xạ 10 góp ý và D-4 sang task; thông số (Task 8, 12); chọn/chụp/xem trước/xóa/đổi chỗ (16, 19); EXIF/nền/ảnh lớn (3, 11, 19); một hợp đồng một review (13, 17, 19); đường cũ (13, 20); không loại tệp âm thầm (9, 16, 19); hủy ba giai đoạn (17, 19; không có nút hủy review); chống đua (10, 17, 19); lỗi canvas/giải mã/`toBlob` (11, 19); thông báo dữ liệu (14, 24); thiết bị di động thật Android + iOS, G-MOBILE (5, 22); phụ thuộc (1, 7, 21).
- **Nhất quán kiểu:** `Size`, `ContractPage`, `Rasterizer`/`RasterResult` (một lần giải mã, thay cho `measure`+`render`), `PdfPageInput`, `PdfBuildError`, `PageProcessingError`, `UploadSource`, `PreparedCache`, `PreparationGuard`, `MultiPageControls`, `startGate` được định nghĩa một lần và dùng đúng tên ở task sau; `normalizePage`, `contentHash`, `possible-duplicate`, `too-few-pages` đã bị loại.
- **Đồng bộ với spec:** D-6, biên "> 6,0 Mpx", D-7 và việc ảnh đơn quá giới hạn hiện lỗi kiểm tra (không tự sang PDF) đã được hợp nhất vào spec (2026-11-13). Thông báo dữ liệu dùng nhãn thử nghiệm cho tới khi có văn bản duyệt (spec 5.G vẫn đúng cho bản phát hành).
- **Giới hạn:** chưa chạy `pdf-lib`; giá trị `limits` là giả thuyết tới Task 6; nội dung/URL thông báo dữ liệu chưa có; Task 5/22 cần thiết bị và người thật; tên API của `pdf-lib` cần đối chiếu typings khi cài đặt.
