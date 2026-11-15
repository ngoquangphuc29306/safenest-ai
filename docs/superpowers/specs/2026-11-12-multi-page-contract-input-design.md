# Thiết kế: nhập nhiều trang ảnh hợp đồng → một PDF (SafeNest AI, MVP)

**Trạng thái (cập nhật Task 24, 2026-11-14):** **đã triển khai** trên nhánh này (tới `3077bc6`), chỉ frontend, không đổi backend/API/DB; chờ Draft PR. Cổng **G-MOBILE** và **G-PRIV** vẫn **BLOCKED**, nên chưa được phát hành sản xuất. Phần văn bản bên dưới là thiết kế đã duyệt; chỗ hành vi thực tế khác nằm ở [bảng đối chiếu](2026-11-12-multi-page-contract-input-spec-reconciliation.md) (đặc biệt: một trang gửi ảnh gốc nên giữ EXIF/GPS, khác §5.B; PDF không có Info dictionary, khác §5.F). Bằng chứng: [báo cáo xác minh Phase 2](2026-11-12-multi-page-contract-input-phase2-verification.md).
**Trạng thái gốc:** bản sửa sau phản hồi của owner. **Duyệt có điều kiện hướng A**.
**Nhánh:** `feat/mobile-multi-page-contract-input`, tạo từ `origin/dev` @ `f833501` (đã gồm PR #24, hotfix iPhone).
**Nền tảng:** trình duyệt web di động **Android và iOS** (không chỉ iPhone). Chính: Android Chrome, iOS Safari; phụ: Samsung Internet, iOS Chrome; hồi quy: Desktop Chrome/Edge. Cổng tương thích di động là **G-MOBILE** (thay `G-MEM` chỉ-iPhone). Nền tảng chưa thử trên thiết bị thật là **UNVERIFIED**; không tuyên bố tương thích đảm bảo khi chưa có bằng chứng.
**Hiệu lực:** khi mâu thuẫn, `docs/superpowers/plans/2026-11-12-multi-page-contract-input.md` là bản mới nhất. Quyết định D-1…D-8 được owner duyệt ngày 2026-11-13 và đã hợp nhất vào đây (D-6: không phát hiện trùng; D-7: PR giữ Draft tới khi G-PRIV PASS; ảnh đơn quá giới hạn hiện lỗi kiểm tra, không tự sang PDF; trường hợp xấu nhất được phép thất bại an toàn).
**Phạm vi:** chỉ frontend. Báo cáo audit chức năng là tài liệu riêng (`FUNCTIONAL_GAP_AUDIT.md`), không nằm trong tài liệu này.

## 0. Quyết định đã được duyệt (nguyên văn tinh thần của owner)

| # | Quyết định | Ghi chú |
|---|---|---|
| Q1 | Tối đa **5 trang ảnh** cho luồng MVP mới. **Không đổi backend.** | Khớp `REVIEW_MAX_OCR_PAGES = 5` (backend, "đề xuất chờ owner xác nhận"). Không nâng nếu chưa có quyết định riêng. |
| Q2 | Cạnh dài **2600 px**, JPEG **0,85**, cảnh báo dưới **1200 px** | **Giả thuyết cho Phase 0, không phải cấu hình sản xuất cuối cùng.** Giá trị cuối cùng do kết quả P0-2 quyết định. |
| Q3 | Thông báo xử lý dữ liệu rõ ràng + **ô xác nhận chưa tích** trước khi tải lên, liên kết tới thông tin xử lý dữ liệu **đã được duyệt thật**. Không tự bịa cam kết riêng tư hay tuyên bố pháp lý. | Xem mục 5.G và cổng **G-PRIV**. |
| Q4 | Duyệt có điều kiện `pdf-lib@1.17.1`, **ghim chính xác**, `import()` động, chịu cổng Phase 0. | Xem mục 6 và cổng **G-DEP**. |

## 1. Mục tiêu, phi mục tiêu, điều không được xảy ra

**Mục tiêu:** chọn nhiều ảnh JPG/PNG từ thư viện; chụp nhiều trang liên tiếp bằng camera; xem trước, thêm, xóa, đổi thứ tự trước khi gửi; ghép thành **một** PDF ≤ 20 MiB gửi qua `POST /contracts` hiện có; một hợp đồng, một review; giữ disclaimer pháp lý; ảnh đủ nét cho OCR tiếng Việt có dấu.

**Phi mục tiêu (MVP):** đổi backend/API/DB/AI; nâng quá 5 trang; trình ghi PDF tự viết; camera tùy biến `getUserMedia`; cắt/xoay tay/chỉnh sáng; lưu nháp qua phiên; OCR phía máy.

**Không được xảy ra:** mất/đổi thứ tự trang; hai hợp đồng hoặc hai review do retry; mất trang âm thầm; ảnh/PDF nằm lại trong kho lưu trữ trình duyệt; làm thay đổi byte của luồng tệp đơn hiện có; PDF bị backend từ chối mà người dùng chỉ biết sau khi upload; nén quá tay làm hại OCR.

## 2. Căn cứ trong repo

| Điểm | Phát hiện (CODE trừ khi ghi khác) | Hệ quả |
|---|---|---|
| `API_CONTRACT.md` mục 7 | `POST /contracts` nhận đúng một `file` PDF/JPEG/PNG ≤ 20 MiB, backend kiểm chữ ký thật | Một PDF `application/pdf`, cùng `FormData` |
| `services/extractions.py` | `REVIEW_MAX_OCR_PAGES=5`; trần `REVIEW_MAX_PAGE_PIXELS=6 000 000` đo trên `rect × RENDER_SCALE(2)` **trước khi** render; quá hạn → `document_exceeds_review_limits` → báo cáo "không đọc được", không gọi Gemini | Kích thước trang PDF phải qua phép tính ở mục 5.A |
| `render_pages` | `page.get_pixmap(matrix=Matrix(2,2), alpha=False)` → PNG, mỗi trang một lần OCR | Độ phân giải OCR = pt × 2 |
| `AI_PIPELINE.md` | PDF không có chữ nhúng → cả PDF đi OCR Gemini, đúng thứ tự trang | Không cần AI thay đổi |
| `useLiveReview.start(file)` | Retry dùng lại hợp đồng + `Idempotency-Key` **chỉ khi cùng đối tượng `File`** (`attempt.current?.file !== file`) | PDF sinh ra phải được giữ nguyên đối tượng tới khi trang đổi |
| `reviewApi.uploadContract` | `FormData`, `form.append('file', file, file.name)`, `AbortSignal`, `UPLOAD_TIMEOUT_MS`; **không có** `Idempotency-Key` cho upload | Hành vi upload giữ nguyên; xem hạn chế ở 5.E |
| `ContractReview.tsx` | Hai input chỉ lấy `files[0]`; kéo-thả một tệp | Giữ nguyên đường cũ (5.C) |
| `DATA_RETENTION.md` v1.1 | Ghi rõ "MVP baseline, **cần rà soát pháp lý và vận hành**"; `MVP_FRONTEND_AI_HANDOFF.md`: không bật trước khi có duyệt privacy/provider/AI | Chưa có văn bản hướng người dùng đã được duyệt → cổng G-PRIV |
| `frontend-ci.yml` | Chỉ `eslint` | Kiểm thử mới phải chạy tay tới khi CI được nâng (xem audit) |

### 2.1 Bằng chứng mới trong vòng này (đã chạy, chỉ đọc)

Script đọc-chỉ (`pdfbudget_probe.py`, nằm ngoài repo) dựng PDF **ảnh-only tổng hợp bằng PyMuPDF** (mỗi trang một JPEG, MediaBox theo pt) rồi cho qua **chính hàm của backend**: `DigitalPdfExtractor.extract`, `_require_within_review_budget` (qua `render_pages`), `render_pages` và `validate_file`. PyMuPDF 1.27.1, `.venv` hiện có, không cài gì, không mạng, dữ liệu tổng hợp.

| Trường hợp | Kết quả thật của backend |
|---|---|
| Trang A4 `595×842 pt` | Render `1191×1684 px` (= pt × 2), định tuyến OCR cả PDF |
| Ảnh `2600×1950 px`, trang `1300×975 pt` | Render **`2600×1950`**; qua `validate_file`; qua trần pixel |
| Ảnh `1950×2600 px`, trang `975×1300 pt` | Render **`1950×2600`** |
| Ảnh `2500×2200 px`, trang `1250×1100 pt` (= 5,5 Mpx) | Render `2500×2200`, qua |
| Ảnh `2600×2600`, trang `1300×1300 pt` (6,76 Mpx) | **Bị từ chối** (`pixels=6 760 000 > 6 000 000`) |
| Ảnh `3000×4000`, trang `3000×4000 pt` (đặt pt = px, sai) | **Bị từ chối** (`48 000 000 px`) |
| 5 trang `1950×2600` | Chấp nhận, ≈ 13,4 MB (ảnh nhiễu = ước tính cận trên về dung lượng) |
| 6 trang | **Bị từ chối** (`page_count 6 > 5`) |

Kết luận có bằng chứng: (1) quy tắc **trang PDF (pt) = pixel ảnh ÷ 2** cho phép backend lấy lại **đúng** pixel ảnh; (2) trần diện tích **≤ 1,5 × 10⁶ pt²** tương đương ≤ 6 Mpx, nên chọn trần client **≤ 5,5 Mpx** (chừa biên); (3) PDF ảnh-only đi đúng đường OCR; (4) 5 trang tới 13–15 MB **vẫn dưới 20 MiB**, vì vậy **không cần "nén dần" tự động** (xem 5.B).
**Chưa chứng minh:** PDF do `pdf-lib` tạo (cấu trúc có thể khác PyMuPDF; strict pypdf), hành vi trên các trình duyệt di động thật (Android Chrome, iOS Safari, …), OCR chất lượng thật.

## 3. Các hướng đã cân nhắc (đã chốt A)

A (chọn): ghép PDF ở frontend. B (để dành): backend nhận nhiều ảnh, `extract_image_batch` đã có ở lớp AI nhưng chưa nối HTTP/DB/worker, cần đổi API contract. C (loại): mỗi ảnh một hợp đồng. Danh sách trang có thứ tự dùng lại được nếu sau này chuyển sang B.

## 4. Kiến trúc thành phần

Mọi file mới nằm trong `features/contract-review/pages/`; `useLiveReview` và `reviewApi` **không đổi**.

```
ContractReviewFlow           điều phối; thêm trạng thái local "preparing" (có Hủy)
 └─ ContractReview           màn upload
     ├─ ĐƯỜNG CŨ (giữ nguyên): "Chọn tệp" (PDF hoặc 1 ảnh) + kéo-thả → selectedFile
     └─ CHẾ ĐỘ NHIỀU TRANG (mới): nút "Chọn nhiều ảnh" + "Chụp từng trang" → <PageList>
pages/
 ├─ limits.ts            MAX_PAGES=5, MAX_PDF_BYTES=20 MiB, ngưỡng ảnh (cấu hình Phase 0), thông điệp lỗi
 ├─ useContractPages.ts  reducer + hook: add/remove/move, cờ cảnh báo, thumbnail, dọn dẹp, giữ File PDF
 ├─ imageToPage.ts       giải mã → chỉnh hướng → hạ cỡ → JPEG blob, một ảnh mỗi lần, giải phóng canvas
 ├─ buildContractPdf.ts  import('pdf-lib'); ghép JPEG blob → File PDF; AbortSignal; trả {file, pageCount}
 ├─ resolveUploadFile.ts quyết định file gửi: đường cũ trả đúng đối tượng File gốc (===)
 └─ PageList.tsx         thumbnail, số trang, lên/xuống, xóa, xem lớn, cờ "có thể trùng"
```

Chuyển nguồn: chọn PDF/tệp đơn bằng "Chọn tệp" luôn thay thế chế độ nhiều trang (có hỏi xác nhận nếu đang có trang). Chế độ nhiều trang cần **≥ 2 trang** để ghép PDF; nếu chỉ có **1 trang**, nút bắt đầu gửi **ảnh gốc nguyên vẹn** (như luồng ảnh đơn). Ảnh đơn vượt giới hạn (> 20 MiB hoặc > 20 Mpx) hiện **lỗi kiểm tra** và **không** tự chuyển thành PDF (D-1).

## 5. Xử lý bảy vấn đề owner nêu

### 5.A Kích thước trang PDF so với render 2x thật của backend và trần 6 Mpx
- **Quy tắc:** với ảnh sau chuẩn hóa `W×H` px: `trang_pt = (W/2) × (H/2)`; backend render ×2 ⇒ lấy lại đúng `W×H`.
- **Trần client** (nhỏ hơn trần backend để chừa biên): cạnh dài ≤ 2600 px **và** `W×H ≤ 5 500 000`. Backend nhận đến **đúng 6 000 000 px** và chỉ từ chối **> 6,0 Mpx**. Khi vượt, hạ cỡ giữ tỷ lệ về trần; **không phóng to** ảnh nhỏ.
- Chỉ `MediaBox`; không `/Rotate`, không `CropBox`, không `UserUnit` (backend đo `page.rect` sau xoay).
- **Đã chứng minh** bằng probe ở 2.1 trên PDF PyMuPDF. **Chưa chứng minh** trên PDF `pdf-lib`: bắt buộc ở P0-1 (đo `rect`, kích thước render, nhận ≤ 6,0 Mpx gồm đúng biên, từ chối > 6,0 Mpx, `validate_file` strict).
- Test hồi quy cố định sau này: một test tương thích backend chạy trong `.venv` backend cho mọi thay đổi `limits`.

### 5.B Nén quá mức làm hại OCR tiếng Việt
- Dấu thanh/dấu mũ nhỏ nên bị phá trước chữ cái nền khi mất nét; số, ngày, tiền đặt cọc đòi hỏi chính xác từng ký tự (xem `AI_INTERFACE_CONTRACT.md`: lỗi OCR ở số/ngày/tiền hạn chế kết luận).
- **Bỏ cơ chế tự hạ chất lượng/độ phân giải khi PDF lớn** (đề xuất cũ). Số liệu 2.1 cho thấy 5 trang ở trần 5,5 Mpx vẫn ≈ 13–15 MB < 20 MiB, nên nén thêm là không cần thiết và gây hại.
- Nếu PDF vẫn > 20 MiB: **báo lỗi rõ** (gợi ý bớt trang/chụp rõ hơn), **không upload**, giữ danh sách trang, **không nén thêm dưới "ngưỡng an toàn OCR"**. Với 5 ảnh khó nén, một PDF hợp lệ trong giới hạn **hoặc** một thất bại an toàn như vậy đều là kết quả chấp nhận được. Ngưỡng này (cạnh dài tối thiểu, chất lượng tối thiểu) **không đoán trước**: lấy từ P0-2.
- Cảnh báo (không chặn) khi cạnh dài < 1200 px; ngưỡng cuối được kiểm chứng ở P0-2.
- Mọi ảnh luôn được vẽ lại qua canvas (bỏ EXIF/GPS và áp hướng), nên có một lần nén JPEG; chất lượng 0,85 (hoặc cao hơn nếu P0-2 cho thấy cần) là giả thuyết.

### 5.C Giữ nguyên **từng byte** luồng tệp đơn hiện có
- "Chọn tệp", kéo-thả và các kiểm tra `validateFile` **không đổi**. `resolveUploadFile` cho đường cũ trả về **chính đối tượng `File` đã chọn** (`===`), không đọc lại, không tái mã hóa, không đổi tên.
- `FormData` vẫn `file` + `file.name` + `file.type`; không thêm trường/tiêu đề; không đổi endpoint, timeout, thứ tự gọi.
- Ảnh đơn trong chế độ nhiều trang cũng gửi đối tượng `File` gốc.
- **Kiểm chứng:** unit (`resolveUploadFile(legacy) === file`); trình duyệt: băm SHA-256 phần `file` của multipart so với SHA-256 tệp gốc cho PDF, JPEG, PNG; so sánh tên tệp và `Content-Type`; chạy cùng kịch bản trên `origin/dev` để làm đối chứng (P0-3).
- **Thay đổi giao diện duy nhất ảnh hưởng đường cũ:** ô xác nhận dữ liệu (5.G), áp dụng cho mọi upload; không đổi byte.

### 5.D Không loại trang âm thầm
- **Bỏ** quy tắc "trùng tên + kích thước + lastModified thì bỏ qua". Thông tin đó không chứng minh hai ảnh giống nhau.
- **Trùng nội dung (D-6):** MVP **không** phát hiện ảnh trùng (băm SHA-256 cả tệp tốn bộ nhớ trên thiết bị di động, `crypto.subtle` không có trên HTTP); người dùng tự thấy trùng qua thumbnail và số trang. Không có trang nào bị loại vì trùng.
- **Vượt 5 trang** (quyết định của tôi, cần owner xác nhận): thêm đủ số trang còn chỗ theo đúng thứ tự chọn, và hiện **thông báo cố định** (`role="alert"`, không tự biến mất) **liệt kê tên các tệp chưa được thêm**; nút thêm bị vô hiệu ở 5 trang. Không có trang nào bị bỏ mà người dùng không được báo.
- Tệp lỗi (không giải mã được, sai loại) **hiện thành trang lỗi** có nút xóa, không biến mất.

### 5.E Ngữ nghĩa hủy: chuẩn bị PDF, upload, review AI bất đồng bộ

| Giai đoạn | "Hủy" làm gì | Giới hạn thật | Trạng thái sau đó |
|---|---|---|---|
| **Chuẩn bị PDF** (trên máy) | `AbortSignal`; kiểm tra giữa các trang; bỏ kết quả đang dở; thu hồi URL/canvas | Một `toBlob`/`save()` đang chạy không ngắt giữa chừng, kết quả bị loại bỏ khi xong | Không có request mạng, không có gì trên server; **giữ nguyên danh sách trang**; có thể bắt đầu lại |
| **Upload** (`POST /contracts`) | `cancelUpload()` hiện có hủy fetch | Nếu request đã tới server trước khi hủy, server **có thể đã tạo hợp đồng** mà client không biết; upload **không có** `Idempotency-Key`, nên bắt đầu lại có thể tạo một hợp đồng thứ hai (hạn chế đang tồn tại, không do tính năng này gây ra) | Giữ nguyên `File` PDF; "Bắt đầu lại" dùng lại cùng file |
| **Review AI** (sau `POST …/reviews`) | **Không có API hủy review** (đã ghi trong code/contract); UI **không** hiển thị nút "Hủy review". Chỉ có "Rời màn hình": dừng polling phía client, review vẫn chạy trên server và mở lại được từ lịch sử/`?review=` | Không thể dừng chi phí AI đã phát sinh | `useLiveReview` hiện có, không đổi |

Thông điệp phải phân biệt rõ "Dừng tạo PDF", "Dừng tải lên", "Rời màn hình (rà soát vẫn tiếp tục)". Ghi hạn chế upload không idempotent trong PR.

### 5.F Giữ hợp đồng upload PDF và kiểm tra của backend
- PDF sinh ra là PDF phẳng: không mã hóa, không script, không form, không tệp đính kèm; ≤ 5 trang; mỗi trang một ảnh JPEG (DCT) vừa trang; kích thước theo 5.A; tên `.pdf`, `Content-Type: application/pdf`; ≤ 20 MiB (kiểm tra ở client trước khi gửi, cùng giới hạn hiện có).
- Metadata trung tính (producer/creator cố định, không tiêu đề/tên/người dùng/thời gian chi tiết). Cần xác nhận P0-1 rằng `pdf-lib` **không** để lộ gì khác ngoài chuỗi trung tính (mặc định của nó có producer riêng, phải ghi đè).
- Phải qua `validate_file` và toàn bộ phép đo của probe ở P0-1. Không thêm trường hay endpoint; backend không đổi.

### 5.G Thông báo xử lý dữ liệu và ô xác nhận (Q3)
- **Ô xác nhận không tích sẵn**; nút "Bắt đầu rà soát" **không bật** cho tới khi tích; trạng thái chỉ trong bộ nhớ (không lưu), áp dụng cho **mọi** đường upload (một quy tắc nhất quán; xác nhận với owner vì nó đổi giao diện đường cũ, không đổi byte). Nhãn dùng `<label>`, mục tiêu bấm ≥ 44 px, lỗi "chưa xác nhận" có `role="alert"`.
- **Nội dung và liên kết: chưa thể hoàn tất.** Kho hiện chỉ có `DATA_RETENTION.md` v1.1 (ghi "cần rà soát pháp lý và vận hành") và ghi chú handoff nói cần duyệt privacy/provider/AI. **Không có văn bản hướng người dùng đã được duyệt.** Do đó đây là cổng **G-PRIV**: owner cung cấp (a) nội dung thông báo được duyệt, (b) URL/trang dẫn tới thông tin xử lý dữ liệu được duyệt. Trước đó (D-7), phần này **không** được merge vào môi trường triển khai tự động; PR giữ Draft, trừ khi owner duyệt riêng một cờ tắt tính năng ở sản xuất đã được kiểm chứng.
- **Được phép nêu ngay** (chỉ những điều kiểm chứng được từ code): ảnh được ghép thành một PDF **trên thiết bị này** trước khi tải lên; **chưa có gì được tải lên** cho tới khi bạn bắt đầu; kết quả AI có thể chưa chính xác (disclaimer hiện có). **Cấm tự thêm:** thời gian lưu, ai truy cập, việc chia sẻ với nhà cung cấp AI, cam kết xóa, mức bảo mật, hay bất kỳ tuyên bố pháp lý nào không có trong văn bản được duyệt.

### 5.H Kiểm chứng trên thiết bị di động (Android Chrome, iOS Safari; phụ: Samsung Internet, iOS Chrome)
Chưa có thiết bị trong phiên này và WebKit chưa được cài, nên **mọi điều dưới đây chưa kiểm chứng**; xem P0-5 và cổng **G-MOBILE** (10 hạng mục) để biết quy trình, tiêu chí và cách ghi bằng chứng. Những hành vi thiết kế đang **giả định** và phải được kiểm tra trên **từng** nền tảng chính: (1) vẽ `<img>` lên canvas tự áp dụng EXIF orientation; (2) `<input type="file" multiple accept="image/jpeg,image/png">` cho chọn nhiều ảnh (bộ chọn Android và iOS khác nhau); (3) `capture="environment"` trả **một** ảnh mỗi lần mở camera; (4) sau camera, trang không bị hủy/tải lại (Android có thể hủy tab khi thiếu bộ nhớ: trang đã chọn mất, đó là hệ quả của việc cố ý không lưu ảnh); (5) HEIC/HEIF và `type` rỗng/`application/octet-stream` từ bộ chọn được xử lý nhẹ nhàng (chỉ nhận JPEG/PNG; `type` rỗng dùng đuôi tệp); (6) ảnh rất lớn (48/108 MP) được **xử lý có giới hạn** (hạ cỡ) hoặc **thất bại nhẹ nhàng**; thành công không được bảo đảm trên máy ít bộ nhớ; (7) trình duyệt thiếu `canvas`/`toBlob`/`File`/`URL.createObjectURL` ⇒ chế độ nhiều trang tắt, đường PDF/ảnh đơn vẫn dùng được. Điểm nào không đúng trên một nền tảng chính ⇒ đổi thiết kế (ví dụ đọc EXIF thủ công, kiểm kích thước từ header trước khi giải mã) trước khi làm giao diện.

## 6. Đánh giá `pdf-lib` (điều kiện của Q4)

| | `pdf-lib@1.17.1` | Phương án dự phòng `@cantoo/pdf-lib@2.11.1` |
|---|---|---|
| Giấy phép | MIT | MIT |
| Bản cuối | 2021-11-06 (gần 5 năm) | 2026-09-15 |
| `npm audit` (thư mục tạm, ngoài repo) | **0** lỗ hổng một lần chạy | chưa chạy |
| Phụ thuộc | pako 1.x, @pdf-lib/upng, @pdf-lib/standard-fonts, tslib | tslib, culori, fflate, node-html-better-parser |
| Kích thước | UMD dựng sẵn 525 KB / 207 KB gzip; ESM tree-shaken **chưa đo trong repo** | chưa đo |

Chỉ dùng `PDFDocument.create`, `addPage`, `embedJpg`, `drawImage`, `save`: ta chỉ **tạo** PDF từ byte do app sinh, không đọc PDF ngoài. Điều kiện (cổng **G-DEP**): ghim chính xác (không `^`), lockfile chỉ thêm các gói dự kiến, `npm audit` trong repo = 0, chunk động tách khỏi chunk đầu, chạy thật trên các trình duyệt di động chính (Android Chrome, iOS Safari; bằng chứng qua G-MOBILE), và PDF qua validator backend. Một điều kiện trượt ⇒ dừng và báo; chưa tự chuyển sang bản fork.

## 7. Luồng dữ liệu

1. Người dùng chọn ảnh (`accept="image/jpeg,image/png"`, `multiple`) hoặc chụp (`capture="environment"`, mỗi lần mở camera một ảnh, sau đó quay lại danh sách với nút "Chụp trang tiếp").
2. `add(files)`: kiểm loại/rỗng; không loại theo tên/kích thước/ngày; thêm tới 5 trang; tệp dư được liệt kê (5.D); tạo thumbnail nhỏ tuần tự; gắn cờ trùng nội dung nếu có.
3. Sắp xếp/xóa/thêm vô hiệu hóa PDF đã tạo.
4. Tích ô xác nhận → "Bắt đầu rà soát": trạng thái `preparing` (Hủy, "Đang tạo PDF… trang k/N"). Mỗi trang: `imageToPage` → JPEG blob (áp EXIF, hạ cỡ theo 5.A/5.B, bỏ EXIF/GPS, `canvas.width = 0`). `buildContractPdf` ghép, kiểm ≤ 20 MiB.
5. File PDF được giữ trong hook rồi `live.start(file)` (upload → tạo review → polling, không đổi). Retry dùng lại cùng `File` ⇒ cùng hợp đồng và cùng `Idempotency-Key` của review.
6. Khi review mở/hoàn tất hoặc thoát/reset: thu hồi object URL, bỏ tham chiếu `File`/Blob.
7. Không ghi `localStorage`, `sessionStorage`, IndexedDB, Cache API; không service worker; không log tên tệp/nội dung. Tải lại trang làm mất các trang đã chọn (cố ý).

## 8. Xử lý lỗi

| Tình huống | Hành vi |
|---|---|
| Loại không hỗ trợ (HEIC, WebP, GIF, PDF lẫn ảnh) | Hiện thành trang lỗi nêu tên tệp; các tệp hợp lệ vẫn được thêm |
| Rỗng/hỏng/không giải mã được | Trang lỗi + "Xóa trang này"; chặn bắt đầu tới khi xử lý |
| Vượt 5 trang | Thông báo cố định có tên tệp chưa thêm (5.D) |
| Ảnh có thể trùng | Cờ cảnh báo, không tự xóa |
| Ảnh nhỏ/mờ | Cảnh báo không chặn |
| `toBlob` trả `null`/hết bộ nhớ/giải mã thất bại | Thông báo an toàn, gợi ý chụp lại; giao diện không treo; danh sách giữ nguyên |
| Tạo PDF thất bại | Lỗi an toàn, không gửi gì, giữ danh sách |
| PDF > 20 MiB | Lỗi rõ, không nén dưới ngưỡng OCR (5.B), không upload |
| Hủy ở các giai đoạn | Theo bảng 5.E |
| Lỗi mạng/429/413/415 khi upload hoặc review | Cơ chế hiện có của `useLiveReview`/`review-error-text`, không đổi |
| Đóng tab/tải lại | Mất trang đã chọn; hỏi xác nhận khi bấm Quay lại nếu còn trang |

## 9. Kế hoạch kiểm thử Phase 0 (cần owner duyệt trước khi chạy)

Phase 0 là **spike vứt bỏ** trên nhánh riêng (không merge); chỉ trên nhánh spike mới được thêm `pdf-lib@1.17.1`, và **chỉ sau khi owner duyệt kế hoạch này**. Dữ liệu: ảnh/PDF **tổng hợp hoặc mẫu không nhạy cảm có sự đồng ý**, không dùng hợp đồng thật.

| ID | Kiểm tra | Cách làm | Tiêu chí đạt | Chặn cổng |
|---|---|---|---|---|
| **P0-1** | PDF `pdf-lib` so với backend thật | Tạo PDF bằng `pdf-lib` (Node) với các ca của bảng 2.1 + biên 5,5/6,0 Mpx; chạy lại probe với `render_pages`, `_require_within_review_budget`, `validate_file`, strict pypdf | `rect` = px/2; render = px ±1; chấp nhận ≤ 6,0 Mpx (gồm đúng 6 000 000 px), từ chối > 6,0 Mpx; PDF ảnh-only vào đường OCR; không lỗi strict; metadata trung tính | G-PDF |
| **P0-2** | Độ nét cục bộ (không gọi OCR trả phí; **CER đã bị loại khỏi MVP**) | 1–2 trang hợp đồng **giả** tiếng Việt chạy qua chuẩn hóa mặc định và `render_pages` của backend ra PNG | Owner xem bằng mắt (dấu thanh còn tách bạch, chiều cao pixel chữ 10 pt); không có ngưỡng đạt/trượt tự chế; OCR thật chỉ làm sau ở staging theo quyết định riêng | (thông tin) |
| **P0-3** | Byte-for-byte đường cũ | Browser mock: tải PDF/JPEG/PNG; băm phần `file` của multipart; so với SHA-256 tệp gốc, tên, `Content-Type`; đối chứng trên `origin/dev` | Giống hệt 100% và không request thừa | G-REGRESSION |
| **P0-4** | Hủy | Chromium mock: hủy lúc chuẩn bị (0 request, giữ trang, không rò URL); hủy upload (fetch abort, giữ File); rời màn hình sau khi tạo review (dừng polling, không tạo review thứ hai) | Đúng bảng 5.E | G-CANCEL |
| **P0-5a** | EXIF và giải mã trên thiết bị di động | Ảnh tổng hợp có dấu hiệu "TRÊN-TRÁI" với EXIF 1–8 + ảnh camera thật dọc/ngang trên **Android Chrome và iOS Safari** (và Samsung Internet/iOS Chrome nếu có); ghép PDF rồi render bằng PyMuPDF kiểm vị trí dấu hiệu; ảnh 48/108 MP | Đúng chiều trên mọi hướng ở **cả hai** nền tảng chính; ảnh 48/108 MP được hạ cỡ hoặc thất bại nhẹ nhàng (không bảo đảm thành công trên máy ít bộ nhớ), không crash tab không giải thích được; nếu `<img>`+canvas sai trên một nền tảng ⇒ đề xuất phương án khác trước khi làm UI | G-MOBILE |
| **P0-5b** | Bộ nhớ và dọn tài nguyên trên thiết bị di động | 5 ảnh 12 MP (và 48 MP nếu máy hỗ trợ) từ thư viện, 5 ảnh camera; 3 lần liên tiếp tạo PDF; bộ đếm URL/canvas; nếu có công cụ: Safari Web Inspector (Mac) / Chrome remote debugging (USB); ghi rõ kiểu máy, OS, trình duyệt | **Hành vi an toàn quan sát được (bắt buộc):** không tải lại/đóng tab, giao diện còn dùng được, bộ đếm = 0 sau mỗi lần (chứng minh **nhả tham chiếu**, không chứng minh bộ nhớ đã thu hồi). **Đo bằng công cụ (tùy chọn):** nếu thiếu ⇒ ghi giới hạn, không tuyên bố bộ nhớ đã thu hồi. Thiết bị chính vẫn **bắt buộc** | G-MOBILE |
| **P0-5c** | Danh tính retry và mất mạng | Chromium mock tự động + thiết bị thật (Android + iOS) với máy chủ giả/staging: tắt mạng giữa upload, bấm thử lại | Cùng SHA-256 và tên tệp, cùng hợp đồng nếu upload đã xong, cùng `Idempotency-Key`; sửa danh sách trang thì tạo file mới; ghi nhận nếu có hợp đồng trùng (upload không idempotent) | G-MOBILE |
| **P0-6** | Phụ thuộc | Trên nhánh spike: ghim chính xác, `npm audit` trong repo, đo chunk đầu và chunk động, xem diff lockfile, giấy phép | Chunk đầu không tăng; chunk động tách riêng; audit 0; chỉ gói dự kiến | G-DEP |
| **P0-7** | Hành vi input, nền/trước và khả năng trình duyệt | Kiểm `capture` (một ảnh mỗi lần) và **quay lại ứng dụng sau camera** (Android: tab có bị hủy?), `multiple` (bộ chọn có cho nhiều ảnh?), HEIC/HEIF và `type` rỗng, tên/kiểu tệp trả về; xuống nền/lên lại khi đang tạo PDF; trình duyệt thiếu canvas/`toBlob` (tắt qua init-script ở Chromium; thiết bị cũ nếu có) | Ghi lại thực tế từng nền tảng; điều chỉnh thiết kế nếu khác giả định | G-MOBILE |

**Cổng chưa giải quyết (tóm tắt):** G-PDF, G-REGRESSION (byte đường cũ), G-DEP, **G-MOBILE** (gộp G-EXIF, G-RETRY, G-INPUT, cổng bộ nhớ và hủy trên thiết bị; thay `G-MEM` chỉ-iPhone) (đều thuộc Phase 0). G-OCR bị loại cùng CER và **G-PRIV** (cần owner cung cấp nội dung/URL đã duyệt). Chưa có cổng nào ở trạng thái "đạt" ngoại trừ bằng chứng từng phần ở mục 2.1 (PyMuPDF, không phải pdf-lib).

## 10. Chiến lược kiểm thử sau Phase 0

Unit (`node:test`): reducer (trần 5, cờ trùng không xóa, tệp dư được liệt kê, vô hiệu hóa PDF, dọn URL); `resolveUploadFile` (`===`); `buildContractPdf` với JPEG tổng hợp (số trang, kích thước trang theo 5.A, thứ tự, hủy); thông điệp lỗi. Tương thích backend trong `.venv` (mục 5.A). Trình duyệt `playwright-cli`: nhiều ảnh, chuỗi chụp, sắp xếp/xóa/thêm, 5 trang, tệp hỏng, ô xác nhận, hủy, **kiểm request upload** (đúng một multipart `file`, N trang đúng thứ tự, không request thừa), không ghi kho lưu trữ, 320/375/390/430 px và zoom 200%, hồ sơ di động giả lập (Chromium) và WebKit nếu cài được; mô phỏng thất bại cấp phát canvas/`toBlob`/giải mã, trình duyệt thiếu tính năng, bộ chọn kiểu Android (`type` rỗng, HEIC). Giả lập **không thay** thiết bị thật. Hồi quy: toàn bộ 168 unit và 13 browser check hiện có, lint, `tsc -b`, build.

## 11. Tiêu chí nghiệm thu

1. Chọn 2–5 ảnh từ thư viện → đủ thumbnail đúng thứ tự; chụp liên tiếp tới 5 trang.
2. Xóa, đổi thứ tự (có thông báo cho trình đọc màn hình), thêm trang; thứ tự cuối = thứ tự trong PDF.
3. Trang `pt = px/2`, ≤ 5,5 Mpx; PDF qua `validate_file`, ≤ 5 trang, ≤ 20 MiB; backend render ra đúng pixel ảnh; OCR đạt ngưỡng P0-2.
4. Không nén dưới ngưỡng an toàn OCR; PDF quá lớn → lỗi rõ.
5. Đường cũ (PDF/ảnh đơn): byte, tên, `Content-Type` giống hệt hiện tại.
6. Không loại trang âm thầm: mọi tệp không thêm/không dùng được đều được liệt kê; không có phát hiện trùng (D-6).
7. Hủy đúng ngữ nghĩa 5.E; không có nút "Hủy review" giả.
8. Một `POST /contracts` multipart một PDF, một contract ID, một review; retry dùng lại cùng File/hợp đồng/`Idempotency-Key`.
9. Ô xác nhận không tích sẵn, chặn bắt đầu; nội dung và liên kết là bản **đã duyệt** (G-PRIV); không có tuyên bố tự bịa.
10. Không có dữ liệu ảnh/PDF trong kho lưu trữ trình duyệt, URL hay log; URL thu hồi, canvas giải phóng.
11. Giao diện không tràn ngang/che ở 320/375/390/430 px và 200% zoom; mục tiêu bấm ≥ 44 px; focus hợp lý sau xóa/đổi chỗ.
12. Toàn bộ test hiện có đạt; không đổi backend/API/DB; chunk đầu không tăng.
13. Cổng Phase 0 đã đạt hoặc được owner miễn trừ bằng văn bản (riêng thiết bị chính **không** được miễn trừ).
14. **G-MOBILE:** ít nhất một thiết bị Android Chrome thật **và** một iOS Safari thật đã chạy đủ 10 hạng mục và PASS, có bản ghi kiểu máy/OS/phiên bản trình duyệt/bằng chứng; nền tảng chưa thử (kể cả Samsung Internet, iOS Chrome) ghi **UNVERIFIED** trong PR; không dùng cụm "tương thích cả Android và iOS" khi chỉ một nền tảng đã thử.
15. HEIC/HEIF và tệp không giải mã được hiện lỗi từng trang rõ ràng; trình duyệt thiếu khả năng ⇒ chế độ nhiều trang tắt có giải thích và đường PDF/ảnh đơn vẫn dùng được.

## 12. Các giai đoạn

- **Phase 0 (spike, không merge):** mục 9. Kết thúc bằng báo cáo kết quả và đề xuất giá trị `limits` cuối cùng.
- **Phase 1:** `limits`, reducer, `imageToPage`, `buildContractPdf`, `resolveUploadFile` + unit + kiểm tra tương thích backend.
- **Phase 2:** `PageList`, nút chọn/chụp, ô xác nhận (cần G-PRIV), `preparing` + hủy, nối `ContractReviewFlow`.
- **Phase 3:** kiểm thử trình duyệt, a11y/zoom/hồi quy, review độc lập.
- **Phase 4:** QA thiết bị di động thật (Android Chrome + iOS Safari, G-MOBILE), cập nhật tài liệu (`docs/frontend`, nêu rõ API không đổi), Draft PR vào `dev`.

## 13. Những điều tôi tự quyết (cần owner xác nhận)

1. Đường cũ "Chọn tệp"/kéo-thả **giữ nguyên hoàn toàn**; chế độ nhiều trang là phần mới và ảnh đơn trong chế độ đó gửi file gốc.
2. Khi chọn quá số chỗ còn lại: thêm phần vừa đủ + thông báo cố định liệt kê tệp chưa thêm (thay vì từ chối cả lô).
3. Ô xác nhận áp dụng cho **mọi** upload, không chỉ đường nhiều trang.
4. Bỏ hẳn "nén dần tự động"; vượt 20 MiB thì báo lỗi.
5. Ngưỡng đạt OCR ở P0-2 (0,5 điểm % CER; 0 lỗi thêm ở số/ngày/tiền) là đề xuất.
6. Nút lên/xuống thay kéo-thả (WCAG 2.5.7).
7. Bản fork `@cantoo/pdf-lib` chỉ là dự phòng, không tự chuyển.

## 14. Giới hạn của tài liệu này
Chưa chạy `pdf-lib`, chưa chạy OCR thật, chưa có thiết bị Android/iOS hay WebKit trong phiên này. Bằng chứng ở 2.1 dùng PDF PyMuPDF tổng hợp và chính hàm backend hiện có; số liệu `npm audit`/kích thước gói lấy từ thư mục tạm ngoài repo. Audit chức năng thiếu nằm ở tài liệu riêng.
