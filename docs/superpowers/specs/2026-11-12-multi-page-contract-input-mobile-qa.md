# QA trên thiết bị di động thật: nhập hợp đồng nhiều trang (Task 22, G-MOBILE)

> Tài liệu cho **owner**. Agent đã dựng và kiểm tra bộ công cụ trên desktop (xem mục 12), **không** chạy trên điện thoại.
> **Quy tắc:** mọi kết quả thiết bị là **UNVERIFIED** cho đến khi một thiết bị vật lý chạy thật và owner ghi kết quả.
> Agent không tự ghi PASS. Playwright Chromium/WebKit trên PC chỉ là giả lập, không phải bằng chứng thiết bị.
> Bắt buộc: ≥ 1 Android Chrome thật **và** ≥ 1 iOS Safari thật. Tùy chọn: Samsung Internet, iOS Chrome, máy cấu hình thấp.
> Nền tảng chính chưa thử ⇒ **UNVERIFIED** ⇒ G-MOBILE giữ BLOCKED, không merge sản xuất.

## 1. Bộ QA gồm gì (tất cả trong `frontend/tests/qa/`)

| Tệp | Vai trò |
|---|---|
| `start-qa.mjs` | Một lệnh: tạo chứng chỉ tự ký (thư mục tạm của OS, không nằm trong repo), chạy mock backend và Vite HTTPS, in URL, Ctrl+C dừng cả hai. `--cleanup` xóa chứng chỉ + tệp đã nhận. |
| `mock-backend.mjs` | **MOCK** Supabase Auth + API SafeNest (chỉ `127.0.0.1:8788`). Đăng nhập bằng **bất kỳ** email/mật khẩu. Lưu tệp nhận được vào `<thư mục tạm>/safenest-qa-uploads/` với tên do server đặt. |
| `vite.qa.config.ts` | Cấu hình Vite **riêng cho QA** (không đụng `vite.config.ts`): HTTPS cổng 5443, proxy cùng origin `/auth/v1`, `/api/v1` và **chỉ** `/__qa/cert.crt` sang mock; không đọc `.env`. Các route điều khiển QA (`/__qa/log`, `fault`, `reset`, `uploads`) chỉ gọi được từ PC tại `http://127.0.0.1:8788`. |
| `qa-info.html` | Trang chẩn đoán không dùng mạng: secure context, `crypto.randomUUID`, canvas `toBlob`, `createImageBitmap`, `capture`, RAM, màn hình… + nút **Copy results**. |
| `desktop-smoke.check.js`, `playwright-cli.qa.json`, `mock-backend.test.mjs` | Kiểm tra của agent trên desktop (không phải bằng chứng thiết bị). |

Vì sao cần HTTPS: trên HTTP qua LAN trình duyệt **không** coi trang là secure context, `crypto.randomUUID()` (tạo Idempotency-Key) không có và luồng thật hỏng ngay sau upload. Mọi thứ cùng một origin nên điện thoại chỉ cần chấp nhận **một** chứng chỉ, không có CORS.

**Đây là mock:** không có hợp đồng nào tới Supabase hay backend thật; review luôn đi `processing` (2 lần poll, mỗi lần ~3 giây) rồi kết thúc ở `needs_attention` + `DOCUMENT_UNREADABLE` (màn hình "Báo cáo cần bạn xem kỹ", không có báo cáo). Đó là trạng thái kết thúc hợp lệ của hợp đồng API, **không** phản ánh chất lượng OCR/AI.

**DataNotice:** ô thông báo dữ liệu và câu chữ của nó là **TEST-ONLY** (G-PRIV đang BLOCKED). Người thử **không** coi đó là nội dung đã được duyệt; chỉ kiểm tra hành vi (Start bị khóa tới khi tích).

## 2. Chuẩn bị

- PC Windows có Node (đã dùng cho `frontend`), `npm install` đã chạy, có `openssl` (Git for Windows có sẵn; script tự tìm, báo lỗi rõ nếu thiếu).
- PC và điện thoại cùng **Wi-Fi riêng tin cậy** (không dùng Wi-Fi công cộng).
- Điện thoại: Android có Chrome; iPhone có Safari. Ghi phiên bản (Chrome: `chrome://version`; iOS: Cài đặt > Cài đặt chung > Giới thiệu).
- Tùy chọn đo bộ nhớ: Mac có Safari (Web Inspector) cho iPhone; cáp USB + `adb` cho Android.

## 3. Khởi động bộ QA (từ thư mục `frontend`)

```powershell
node tests/qa/start-qa.mjs
```

- Nếu PC có nhiều địa chỉ mạng, script liệt kê và yêu cầu chọn: dùng địa chỉ của card **Wi-Fi**, ví dụ `node tests/qa/start-qa.mjs --ip 192.168.1.215`.
- Lần đầu Windows Firewall có thể hỏi cho `node.exe`: chỉ cho phép **Private networks**, không chọn Public.
- Script in ra: URL app, `/ai-review`, `qa-info`, URL tải chứng chỉ, nhật ký `/__qa/log`, nơi lưu upload, vân tay SHA-256 của chứng chỉ, lệnh bật lỗi giả lập. Giữ cửa sổ mở; **Ctrl+C** để dừng.
- Chứng chỉ được tái sử dụng (hiệu lực 14 ngày) khi IP không đổi, để chứng chỉ đã tin cậy trên iPhone vẫn dùng được.
- **Kiểm tra trước (bắt buộc):** trên PC chạy `curl.exe -k -i https://localhost:5443/.env`. Kết quả phải là **403 hoặc 404** (hoặc trang HTML của app), **không** được là nội dung tệp cấu hình (các dòng `TÊN=giá trị`). Nếu thấy nội dung tệp: **dừng ngay** (Ctrl+C), không mở cho điện thoại, báo agent (không chép nội dung đó vào đâu cả).
- Nếu kit bị tắt đột ngột (đóng cửa sổ, kill), cổng 5443/8788 có thể còn bị chiếm và lần chạy sau báo "cannot listen"/"Port is already in use". Tìm và dừng tiến trình:
  ```powershell
  Get-NetTCPConnection -State Listen -LocalPort 5443,8788 | Select-Object LocalPort,OwningProcess
  Stop-Process -Id <OwningProcess>   # chỉ khi đó là node.exe của kit
  ```
- Tùy chọn cổng: `--port <1-65535>` và `--mock-port <1-65535>` (số nguyên).

## 4. Mở app trên điện thoại và chấp nhận chứng chỉ

1. Mở `https://<IP>:5443/tests/qa/qa-info.html`.
   - **Android Chrome:** màn hình "Your connection is not private" ⇒ **Advanced** ⇒ **Proceed to <IP> (unsafe)**.
   - **iOS Safari:** "This Connection Is Not Private" ⇒ **Show Details** ⇒ **visit this website** ⇒ xác nhận **Visit Website**.
   - Tùy chọn iOS (nếu cách trên không cho secure context): mở `https://<IP>:5443/__qa/cert.crt` ⇒ cho phép tải hồ sơ ⇒ Cài đặt > **Đã tải về hồ sơ** ⇒ Cài đặt ⇒ Cài đặt chung > Giới thiệu > **Cài đặt tin cậy chứng nhận** ⇒ bật tin cậy hoàn toàn cho "SafeNest QA". So vân tay SHA-256 trong hồ sơ với dòng `SHA-256` script in ra.
   - **BẮT BUỘC sau khi thử xong (nếu đã cài hồ sơ):** tắt tin cậy hoàn toàn (Cài đặt chung > Giới thiệu > Cài đặt tin cậy chứng nhận) **và** gỡ hồ sơ (Cài đặt chung > VPN & Quản lý thiết bị > SafeNest QA > Xóa hồ sơ). Lý do: chứng chỉ này là **CA gốc tự ký (CA:TRUE)**; khi được tin cậy hoàn toàn, iPhone tin **mọi** chứng chỉ HTTPS do khóa này ký cho **bất kỳ trang web nào**; khóa riêng nằm **không mã hóa** trong `%TEMP%\safenest-qa-cert` cho tới khi chạy `--cleanup`; và `--cleanup` **không** gỡ được tin cậy trên điện thoại. Ghi việc này vào dòng "Gỡ hồ sơ + tắt tin cậy" trong bảng kết quả (mục 10).
2. `qa-info` **BẮT BUỘC** hiện `isSecureContext: true` và `typeof crypto.randomUUID: function` (dòng xanh "OK"). Bấm **Copy results** và lưu đoạn văn bản làm bằng chứng.
   - Nếu **false** trên Android: dừng, dùng cách USB (bên dưới).
   - Nếu **false** trên iOS: cài và tin cậy chứng chỉ như mục tùy chọn ở trên, rồi tải lại `qa-info`.
3. **Android qua USB (`adb reverse`, localhost là secure context):** dừng kit (Ctrl+C), bật USB debugging, rồi:
   ```powershell
   node tests/qa/start-qa.mjs --localhost
   adb reverse tcp:5443 tcp:5443
   ```
   Trên điện thoại mở `https://localhost:5443/tests/qa/qa-info.html` (vẫn phải Proceed qua cảnh báo chứng chỉ; **không** có `http://`, server chỉ chạy HTTPS). Chế độ này app chỉ nghe trên `127.0.0.1` của PC. Gỡ: `adb reverse --remove tcp:5443`.
   Lưu ý: app được build với origin cố định; ở chế độ `--localhost` phải mở bằng `localhost`, ở chế độ LAN phải mở bằng đúng IP đã in (mở sai origin ⇒ đăng nhập/upload lỗi mạng).
4. **Nếu đăng nhập hoặc tải trang lỗi:** (a) mở sai origin: phải dùng đúng `https://<IP>:5443` script in ra (hoặc `https://localhost:5443` ở chế độ `--localhost`), không dùng IP khác hay `http://`; (b) chưa chấp nhận chứng chỉ: mở lại `qa-info` và làm lại bước 1; (c) kit không chạy hoặc đã dừng: xem cửa sổ PowerShell, khởi động lại; (d) firewall chặn: điện thoại không mở được trang nào ⇒ cho phép `node.exe` trên mạng Private (Windows Defender Firewall > Allow an app) và kiểm tra PC, điện thoại cùng Wi-Fi.
5. Mở `https://<IP>:5443/` ⇒ **Đăng nhập** ⇒ email/mật khẩu **bất kỳ** (ví dụ `tester@example.invalid` / `mock`). Đây là mock: **không** nhập tài khoản thật. Sau đó vào `https://<IP>:5443/ai-review` (hoặc mục "Rà soát AI").

## 5. Dữ liệu thử (chỉ dữ liệu giả)

**Quy tắc:** KHÔNG BAO GIỜ chụp hợp đồng thật, giấy tờ tùy thân, người thật hay thông tin cá nhân. Chỉ dùng fixture và trang in giả.

- Fixture trong `frontend/tests/fixtures/pages/`: `orientation-1..8.jpg` (bộ EXIF), `tiny-300x200.jpg`, `transparent.png`, `huge-6000x4000.jpg` (24 MP), `huge-8000x6000.jpg` (48 MP), `huge-12000x9000.jpg` (108 MP), `fake.heic`, `fake.heif`, `corrupt.jpg`, `truncated.jpg`.
- Bộ worst-case 5 ảnh 12 MP khó nén (không commit), từ thư mục gốc repo:
  ```powershell
  $env:PYTHON_DOTENV_DISABLED='1'
  <backend venv>\Scripts\python.exe -I frontend/tests/fixtures/make_page_fixtures.py --worst-case $env:TEMP\qa-worst
  ```
  (`<backend venv>`: thư mục `.venv` của backend có Pillow; hỏi agent đường dẫn nếu chưa rõ.)
- Chép vào **thư viện ảnh**: Android qua cáp USB/Drive vào `Pictures`; iOS qua AirDrop hoặc Files ⇒ "Lưu vào Ảnh" (ghi lại nếu tên/định dạng bị đổi). Chép thêm vài tệp vào ứng dụng **Files/Tệp** để thử bộ chọn tệp.
- Cách không cần cáp (khi kit đang chạy): trên điện thoại mở `https://<IP>:5443/tests/fixtures/pages/<tên tệp>` (ví dụ `orientation-6.jpg`) rồi lưu: Android Chrome nhấn giữ ảnh ⇒ **Tải hình ảnh xuống**; iOS Safari nhấn giữ ảnh ⇒ **Lưu vào Ảnh** (tệp không hiển thị được như `.heic`, `corrupt.jpg` ⇒ nút Chia sẻ ⇒ **Lưu vào Tệp**). Bộ worst-case không nằm trong repo nên chép bằng cáp/AirDrop.
- iOS: bộ chọn có thể làm mờ (không cho chọn) `fake.heic`/`fake.heif` do bộ lọc `accept` của ô chọn tệp. Đó là một **quan sát** cần ghi lại ở M4, không phải lỗi của người thử.
- In 5 trang văn bản giả (ví dụ "HỢP ĐỒNG MẪU – DỮ LIỆU GIẢ – Trang 1/5") để chụp bằng camera, cả dọc lẫn ngang.
- HEIC thật: trên iPhone chụp một ảnh ở định dạng mặc định (High Efficiency) của **trang in giả**.

## 6. Lỗi giả lập và nhật ký (chạy trên PC, cửa sổ PowerShell thứ hai)

```powershell
curl.exe -X POST "http://127.0.0.1:8788/__qa/fault?mode=upload-503-once"
curl.exe http://127.0.0.1:8788/__qa/log
curl.exe http://127.0.0.1:8788/__qa/uploads
curl.exe -X POST http://127.0.0.1:8788/__qa/reset   # xóa trạng thái + nhật ký (tệp đã lưu vẫn giữ)
```

Các route điều khiển này **chỉ** gọi được từ PC (mock nghe `127.0.0.1`, proxy cổng 5443 chỉ chuyển `/__qa/cert.crt`): điện thoại và máy khác trong Wi-Fi không đọc được nhật ký, không bật lỗi, không reset. Lỗi đã bật chỉ áp dụng cho **lần upload hợp lệ kế tiếp**: một upload bị từ chối (multipart hỏng, 413, 415) không làm mất lỗi đã bật.

| `mode` | Mock làm gì (một lần, rồi tự về `none`) | Kỳ vọng trên app |
|---|---|---|
| `none` | Bình thường | — |
| `upload-503-once` | Nhận đủ tệp, **không lưu**, trả 503 | Lỗi "Dịch vụ tạm thời không khả dụng" + ghi chú "Chưa xác nhận được kết quả tải lên…"; **Thử lại** gửi lại **cùng bytes** (cùng `sha256` trong log); 1 hợp đồng |
| `upload-timeout-once` | Nhận đủ tệp, **không lưu**, không trả lời (giữ 200 s) | Sau **180 s** (giới hạn upload của app) app báo "Không kết nối được máy chủ SafeNest…" (timeout được hiển thị như lỗi mạng) + ghi chú; Thử lại ⇒ cùng bytes; 1 hợp đồng |
| `drop-connection-once` | **Lưu** hợp đồng rồi cắt kết nối giữa chừng câu trả lời | Lỗi kết nối + ghi chú; Thử lại tạo **hợp đồng thứ hai (trùng)**. Đây là hành vi đã biết (upload không idempotent); ghi nhận số hợp đồng trong mục Hợp đồng |
| `review-create-500-once` | Upload thành công; tạo review trả 500 | Lỗi, **không** có ghi chú; Thử lại **không** upload lại, gửi lại **cùng** Idempotency-Key; 1 hợp đồng, 1 review |

Cùng `sha256` giữa lần lỗi và lần thử lại chỉ chứng minh **cùng bytes** được gửi lại, không chứng minh app đã dùng lại đúng PDF đã chuẩn bị (PDF tạo lại từ cùng ảnh cũng có thể trùng bytes).

Ghi chú "chưa xác nhận" chỉ xuất hiện khi lỗi ở bước upload thuộc loại mạng/timeout/phản hồi hỏng hoặc HTTP 408/502/503/504; lỗi 4xx/500 ở bước upload và mọi lỗi sau upload thì không.

Nhật ký `/__qa/log`: thời gian, phương thức, đường dẫn (không query), mã trạng thái; với upload: tên tệp gốc, kiểu khai báo, kích thước, SHA-256, loại theo magic bytes (pdf/jpeg/png), số trang PDF (đếm từ điển `/Type /Page`; để `null` thay vì đoán nếu PDF dùng object stream), tên tệp đã lưu. Nhật ký **không** chứa token, mật khẩu hay nội dung tệp.

## 7. Danh sách M1–M10 (giống nhau cho mỗi thiết bị)

Trước mỗi nhóm: `qa-info` OK; đã đăng nhập mock; mở `/ai-review`. Sau mỗi lần gửi: xem `/__qa/log` trên PC. Ghi PASS/FAIL/NOT-TESTED + bằng chứng.

| # | Thao tác | Kỳ vọng |
|---|---|---|
| **M1** Chọn nhiều ảnh từ thư viện | Nút chọn ảnh ⇒ chọn 3 ảnh `orientation-*` cùng lúc | Ghi bộ chọn cho chọn tối đa bao nhiêu; nếu chỉ cho một ảnh/lần thì thêm lần lượt vẫn đủ 3 trang theo đúng thứ tự chọn |
| **M2** Chụp tuần tự bằng camera | Nút chụp ⇒ chụp trang in giả 1 ⇒ quay lại app ⇒ lặp tới 3 trang | Mỗi lần thêm đúng 1 trang. **Android:** ghi tab có bị tải lại/hủy không, trang đã thêm có mất không. iOS: ghi nếu ảnh trả về là HEIC/JPEG |
| **M3** EXIF/giải mã/ảnh rất lớn | Thêm `orientation-1..5` (tối đa 5) rồi gửi; lặp với `6..8`; thêm `huge-8000x6000.jpg`, `huge-12000x9000.jpg` cùng ảnh khác; rồi **chỉ một** ảnh `huge-12000x9000.jpg` (một trang) ⇒ tích xác nhận ⇒ Bắt đầu | PDF có chiều đúng (agent kiểm bằng probe, mục 9); ảnh 48/108 MP được hạ cỡ **hoặc** báo lỗi nhẹ nhàng trên dòng trang; **không** crash/tải lại tab không giải thích. Thành công không bắt buộc trên máy ít RAM. Ảnh đơn quá lớn bị **chặn** với thông báo "Ảnh này vượt giới hạn tải lên…" và log **không** có upload |
| **M4** JPEG/PNG; HEIC/HEIF | Thêm `tiny-300x200.jpg`, `transparent.png`; rồi `fake.heic`, `fake.heif`, HEIC thật | JPEG/PNG thêm được; HEIC/HEIF hiện lỗi trên dòng trang **nêu rõ HEIC** và tên tệp, không treo. Ghi lại nếu iOS tự đổi HEIC sang JPEG khi chọn |
| **M5** Xem trước/sắp xếp/xóa/thêm/giới hạn | Thêm 3 trang; dùng nút lên/xuống; xóa 1; thêm lại; chọn thêm khi đã 4 trang 3 ảnh | Ảnh xem trước đúng; thứ tự đổi đúng và được đọc; đủ 5 trang thì điều khiển thêm bị khóa; ảnh thừa ⇒ thông báo nêu **tên tệp** chưa thêm; dòng lỗi nêu tên tệp |
| **M6** 5 trang worst-case × 3 lần liên tiếp | Thêm 5 ảnh worst-case 12 MP ⇒ tích xác nhận ⇒ Bắt đầu; đợi tới màn hình kết quả ⇒ Quay lại ⇒ lặp 3 lần | Mỗi lần **hoặc** PDF hợp lệ ≤ 20 MiB được upload (log: `pdfPages: 5`) **hoặc** lỗi rõ ràng và **không** upload. Không tải lại/crash tab, giao diện vẫn dùng được. Đo bộ nhớ chỉ khi có công cụ (mục 8); **không** kết luận "bộ nhớ đã thu hồi" khi không đo |
| **M7** Nền/khóa màn hình | (a) Bắt đầu tạo PDF 5 trang ⇒ ngay lập tức chuyển app khác hoặc khóa màn hình 10 giây ⇒ quay lại. (b) Lặp lại nhưng đợi tới khi đang "tải lên" rồi mới chuyển nền | (a) chuẩn bị bị hủy, các trang còn nguyên, log **không** có upload mới. (b) upload **không** bị hủy vì chuyển nền; tiếp tục hoặc báo lỗi mạng rõ ràng |
| **M8** Hủy/mạng/thử lại | Bấm Bắt đầu: nút "Dừng tạo PDF"/"Hủy tải lên" xuất hiện **phía trên** nút Bắt đầu và nhận focus; bấm đúp nhanh vào Bắt đầu (lần chạm vào nút Dừng/Hủy trong 600 ms đầu bị bỏ qua). Sau đó hủy khi đang tạo PDF ("Dừng tạo PDF"); hủy khi đang tải lên ("Hủy tải lên"); bật chế độ máy bay giữa upload rồi tắt và Thử lại; lần lượt bật từng `mode` ở mục 6 rồi Bắt đầu + Thử lại | Start bị khóa tới khi tích ô xác nhận dữ liệu. Nút Dừng/Hủy ở trên Start và nhận focus (trình đọc màn hình đọc tên nút); bấm đúp không gây hủy ngoài ý muốn và log chỉ có **một** upload. Hủy không upload/không tạo review. Kỳ vọng theo bảng mục 6: cùng bytes khi thử lại; ghi chú "chưa xác nhận" chỉ với mạng/timeout/503 (và 408/502/504); một hợp đồng một lần upload được xác nhận; **ghi nhận khi có hợp đồng trùng** (mục Hợp đồng và `/__qa/uploads`). Kiểm thêm: gửi 1 PDF đơn và 1 ảnh đơn qua đường cũ vẫn chạy |
| **M9** Bố cục/trợ năng/xoay | Kiểm ở kích thước máy; tăng cỡ chữ hệ thống lớn nhất và zoom 200%; VoiceOver (iOS) / TalkBack (Android) lướt nhanh qua màn hình; xoay máy khi đang tạo PDF | Không tràn ngang; vùng bấm ≥ 44 px (đủ dễ bấm); trình đọc màn hình đọc được tên nút (Xóa trang n, Chuyển trang…), thứ tự hợp lý, trạng thái được thông báo; xoay không làm hỏng/không upload ngoài ý muốn |
| **M10** Xử lý nhẹ nhàng | Từ chối quyền camera; mở bộ chọn/camera rồi hủy; thêm `corrupt.jpg`, `truncated.jpg`, `fake.heic`; xoay máy khi đang thêm ảnh | Không đổi trạng thái/không lỗi khi hủy; từ chối quyền có thông báo hoặc không có tác dụng phụ; tệp hỏng ⇒ lỗi trên dòng trang. Nhánh "trình duyệt thiếu canvas/`toBlob`/`File`/`URL`" là **bằng chứng tự động** (Task 11, 19), không phải thiết bị |

**Smoke tùy chọn** (Samsung Internet, iOS Chrome): `qa-info` + M1 + một lần gửi 2 trang + M4 HEIC. Ghi UNVERIFIED nếu không thử.

## 8. Đo bộ nhớ (tùy chọn, tách khỏi quan sát an toàn)

- iOS: Mac ⇒ Safari > Develop > [iPhone] > trang ⇒ Timelines (Memory). Bật Web Inspector trên iPhone: Cài đặt > Safari > Nâng cao.
- Android: `chrome://inspect` trên PC qua USB, hoặc `adb shell dumpsys meminfo com.android.chrome` (Samsung: `com.sec.android.app.sbrowser`) trước/sau M6.
- Heap snapshot không thấy bộ nhớ giải mã ảnh/GPU. Không đo ⇒ ghi "không đo"; **không** suy ra bộ nhớ đã thu hồi từ "không crash".

## 9. Bằng chứng và việc agent kiểm sau

Thu thập: ảnh chụp/ghi màn hình (chỉ dữ liệu giả, che IP nếu muốn), đoạn **Copy results** của `qa-info`, và sau mỗi phiên lưu `http://127.0.0.1:8788/__qa/log` và `http://127.0.0.1:8788/__qa/uploads` (trên PC) thành tệp (`curl.exe ... -o qa-log-<máy>.json`).
Gửi cho agent: các JSON trên + bảng kết quả. Agent sẽ chạy probe backend thật trên các PDF điện thoại đã gửi (từ thư mục gốc repo, PowerShell):

```powershell
$dir = Join-Path $env:TEMP "qa-probe-$(Get-Date -Format yyyyMMdd-HHmmss)"
New-Item -ItemType Directory $dir | Out-Null
Copy-Item "$env:TEMP\safenest-qa-uploads\*.pdf" $dir
cd backend
$env:PYTHON_DOTENV_DISABLED='1'; $env:PDF_COMPAT_IN=$dir
<backend venv>\Scripts\python.exe -I -c "import sys; sys.path.insert(0, '.'); exec(open('../frontend/tests/compat/backend_pdf_probe.py', encoding='utf-8').read())"
```

Probe chạy validator upload, ngân sách review và render 2x của backend thật cùng kiểm tra cấu trúc (số trang, kích thước, không metadata/JavaScript). Nó chỉ chứng minh **tệp** hợp lệ, không chứng minh hành vi trên máy.

## 10. Mẫu bảng kết quả (owner điền; mặc định UNVERIFIED)

**Ma trận thiết bị**

| Nền tảng | Kiểu máy | OS + phiên bản | Trình duyệt + phiên bản | RAM | Ngày | Người thử | Trạng thái nền tảng |
|---|---|---|---|---|---|---|---|
| Android (bắt buộc) | UNVERIFIED | UNVERIFIED | Chrome UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| iOS (bắt buộc) | UNVERIFIED | UNVERIFIED | Safari UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| Android (tùy chọn) | UNVERIFIED | UNVERIFIED | Samsung Internet UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| iOS (tùy chọn) | UNVERIFIED | UNVERIFIED | Chrome iOS UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED |

**Kết quả từng thiết bị** (chép bảng này cho mỗi thiết bị; kết quả: PASS / FAIL / NOT-TESTED)

| Mục | Kết quả | Ghi chú (trường hợp không hỗ trợ gặp phải) | Bằng chứng (tệp/ảnh) |
|---|---|---|---|
| qa-info (secure context + randomUUID) | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| M1 | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| M2 | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| M3 | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| M4 | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| M5 | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| M6 | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| M7 | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| M8 | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| M9 | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| M10 | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| Đã tắt tin cậy + gỡ hồ sơ chứng chỉ (iOS, bắt buộc nếu đã cài; ghi "không cài" nếu chỉ dùng "visit this website") | UNVERIFIED | UNVERIFIED | UNVERIFIED |

Chấp nhận (Task 22): owner ghi **PASS** M1–M10 (không còn NOT-TESTED) trên **cả hai** nền tảng chính. Một nền tảng chưa thử ⇒ PR ghi nền tảng đó UNVERIFIED, không dùng cụm "tương thích cả Android và iOS".

## 11. An toàn và dọn dẹp

- Chỉ Wi-Fi riêng tin cậy. Cổng 5443 mở ra LAN và phục vụ cả mã nguồn frontend (dev server), không xác thực thật (đã kiểm `.env` ở mục 3). Mock chỉ nghe `127.0.0.1`; qua cổng 5443 chỉ có `/auth/v1`, `/api/v1` (mock) và `/__qa/cert.crt` (chứng chỉ công khai). Nhật ký, bật lỗi, reset và danh sách upload chỉ gọi được từ PC. Máy khác trong Wi-Fi vẫn có thể đăng nhập mock và upload (tối đa 20 MiB mỗi lần) vào thư mục tạm của PC: tắt kit ngay khi xong.
- **Chứng chỉ là CA gốc tự ký (CA:TRUE).** Khóa riêng nằm không mã hóa trong `%TEMP%\safenest-qa-cert` tới khi `--cleanup`. Nếu đã cài hồ sơ trên iPhone: **bắt buộc** tắt tin cậy hoàn toàn và gỡ hồ sơ (mục 4); `--cleanup` không làm việc đó.
- Không dùng dữ liệu thật; tài khoản là mock.
- Xong phiên: Ctrl+C, rồi `node tests/qa/start-qa.mjs --cleanup` (xóa `<temp>/safenest-qa-cert` và `<temp>/safenest-qa-uploads`; hãy để agent chạy probe **trước** khi cleanup). **Tắt tin cậy và gỡ hồ sơ chứng chỉ trên iPhone (bắt buộc nếu đã cài)**, `adb reverse --remove tcp:5443`, xóa ảnh giả khỏi điện thoại nếu muốn. Quy tắc firewall cho `node.exe` có thể xóa trong Windows Defender Firewall.

## 12. Desktop KHÔNG chứng minh được gì

Agent đã chạy "desktop harness smoke" (Chromium và WebKit trên Windows, xem `task-22-report.md`): chỉ chứng minh bộ QA hoạt động (HTTPS, proxy, mock, lỗi giả lập, luồng 2 trang ⇒ 1 PDF). Desktop **không** chứng minh: bộ chọn ảnh/camera thật, tải lại tab Android sau camera, HEIC thật của iPhone, giới hạn bộ nhớ/giải mã của điện thoại, nền/khóa màn hình thật, mạng di động thật, trình đọc màn hình, cảm ứng, xoay máy, chấp nhận chứng chỉ trên điện thoại. Tất cả những mục đó là **UNVERIFIED** cho tới khi owner chạy trên thiết bị thật.

## 13. Bản ghi báo cáo của owner (2026-11-14) và trạng thái G-MOBILE

**Owner báo cáo (2026-11-14), ý nguyên văn:** các bài thử di động thật còn lại "đã hoàn thành thành công".

**Phân loại:** báo cáo **của owner, chung chung, không có nhật ký hay tệp kèm theo để đối chiếu**. Agent không chuyển bất kỳ ô nào sang PASS dựa trên báo cáo này.

| Nguồn bằng chứng | Quan sát của agent |
|---|---|
| Nhật ký mock `/__qa/log` (bản lưu, phụ lục A) | Chỉ **một** lần đăng nhập (2026-11-14T01:46:30Z), hai lần `GET /api/v1/me`, hai `GET /api/v1/rooms` trả 401 (mock không phục vụ danh sách phòng), một `GET /favicon.ico` 404. **Không có** `POST /api/v1/contracts` (không upload), không tạo review, không poll. |
| Thư mục `<temp>/safenest-qa-uploads` | Rỗng: không có PDF hay ảnh nào được gửi tới mock (tệp chỉ bị xóa bởi `--cleanup`, nên thư mục rỗng nghĩa là không có upload từ lần dọn gần nhất). |
| Thông tin thiết bị | Không có: kiểu máy, hệ điều hành, trình duyệt + phiên bản đều chưa được cung cấp. Nhật ký mock không ghi User-Agent nên không xác định được thiết bị nào đã gửi request. |
| Kết quả từng mục M1–M10, ảnh chụp, PDF | Không nhận được. |

`/favicon.ico` không thuộc route nào được proxy (`/auth/v1`, `/api/v1`, `/__qa/cert.crt`), nên request này nhiều khả năng đến từ một trình duyệt trên PC mở trực tiếp `http://127.0.0.1:8788/__qa/log`; không có cách nào biết lần đăng nhập đến từ điện thoại hay từ PC.

Giới hạn của việc đối chiếu: nhật ký chỉ chứa các request từ lần khởi động/`reset` gần nhất của mock; nó không chứng minh điều gì về các phiên trước đó, nhưng cũng không có tệp upload nào còn lại.

**Kết luận:** mọi ô của bảng mục 10 vẫn **UNVERIFIED**; **G-MOBILE vẫn BLOCKED**. Bằng chứng iPhone 12 Pro Max / iOS 27 / Safari ở Phase 0 (xem [báo cáo Phase 0](2026-11-12-multi-page-contract-input-phase0-findings.md), mục 5) là **một phần** và chạy trên **trang spike**, không phải giao diện đã giao; nó không thay được M1–M10.

**Để đóng G-MOBILE, owner cần cung cấp** (cho ≥ 1 Android Chrome thật **và** ≥ 1 iOS Safari thật):
1. Kiểu máy, phiên bản hệ điều hành, trình duyệt + phiên bản (RAM nếu biết), ngày thử, người thử.
2. Kết quả **từng mục** M1–M10 (PASS / FAIL / NOT-TESTED) kèm ghi chú, theo bảng mục 10, và dòng gỡ hồ sơ chứng chỉ trên iOS (nếu đã cài).
3. Đoạn "Copy results" của `qa-info` trên mỗi máy.
4. Nhật ký `http://127.0.0.1:8788/__qa/log` và `/__qa/uploads` lưu sau phiên thử có upload, để agent chạy probe backend trên các PDF (mục 9).
5. Tùy chọn: ảnh chụp/ghi màn hình không chứa dữ liệu thật, SHA-256 của các PDF đã gửi.

### Phụ lục A. Nhật ký mock đã lưu (2026-11-14)

Bản lưu `qa-log-final.json` (nhật ký không chứa token, mật khẩu hay nội dung tệp), sao nguyên văn:

```json
{"fault":"none","entries":[{"time":"2026-11-14T01:46:30.515Z","method":"POST","path":"/auth/v1/token","status":200,"grant":"password"},{"time":"2026-11-14T01:46:30.580Z","method":"GET","path":"/api/v1/me","status":200},{"time":"2026-11-14T01:46:30.611Z","method":"GET","path":"/api/v1/rooms","status":401},{"time":"2026-11-14T01:46:30.614Z","method":"GET","path":"/api/v1/rooms","status":401},{"time":"2026-11-14T01:46:51.137Z","method":"GET","path":"/favicon.ico","status":404},{"time":"2026-11-14T02:23:35.759Z","method":"GET","path":"/api/v1/me","status":200}]}
```
