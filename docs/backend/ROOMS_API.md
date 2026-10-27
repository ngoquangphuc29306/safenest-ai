# API đọc phòng — bản triển khai đề xuất, chờ nhóm thống nhất

Hai endpoint đã có code: `GET /api/v1/rooms` và `GET /api/v1/rooms/{listing_id}`.
`API_CONTRACT.md` v1.3 đã quy định đường dẫn, nhóm bộ lọc và quy tắc công khai, nhưng
chưa chốt tên query parameter, JSON response hoặc phân trang. **Các chi tiết bên dưới
là đề xuất đang được code sử dụng để review, không phải quyết định đã được duyệt.**

## Kết quả kiểm thử thủ công người dùng đã báo lại

- Trước khi seed, trên backend kết nối Supabase dev: list **HTTP 200**, items=[],
  limit=20, offset=0, has_more=false; detail UUID không tồn tại **HTTP 404**.
- Detail `abc` đã trả envelope `VALIDATION_ERROR`; **chưa ghi nhận HTTP status** lần thử đó.
  Code/mock test mong đợi 422, chưa coi là status đã xác minh thật.
- Lượt kiểm thử sau seed trên Supabase dev, được báo lại ngày **2026-10-26**:
  seed một DO block chạy thành công; query xác minh có đủ bốn phòng, chỉ `[DEMO] Public room`
  có `is_public=true`. API danh sách trả đúng một phòng Public room.
- Chi tiết Public room trả giá thuê **3000000 VND**, **deposit=null**, diện tích **20.5 m²**,
  **2 ảnh metadata** và **3 phụ phí**. Đây là nội dung response đã quan sát; chưa ghi nhận
  HTTP status của lượt gọi có dữ liệu từ terminal.
- Chi tiết Draft, Landlord hidden và Admin blocked đều trả mã ứng dụng
  `RESOURCE_NOT_ACCESSIBLE`. **Chưa ghi nhận HTTP status** các lượt gọi này; không dùng
  mã ứng dụng để suy ra rằng HTTP 404 đã được kiểm chứng thực tế cho ba phòng đó.
- Chưa kiểm thử thực tế đầy đủ filter, sort, phân trang, upload/download hoặc toàn bộ
  grants/RLS. Một phòng công khai và các response trên chưa chứng minh các luồng đó.

Người dùng xác nhận thêm năm kết quả JSON trên dev, tất cả với
`province=[DEMO] Province`:

| Query parameters ngoài province | JSON đã quan sát |
| --- | --- |
| `max_rent_vnd=2000000` | `items=[]` |
| `min_rent_vnd=3000000&max_rent_vnd=3000000` | Một Public room |
| `max_deposit_vnd=0` | `items=[]`; cọc NULL không bị coi là 0 |
| `limit=1&offset=0` | Một Public room, `has_more=false` |
| `limit=1&offset=1` | `items=[]`, `has_more=false` |

**Chưa ghi nhận HTTP status của năm lượt gọi này.** Đây là kiểm thử một số bộ lọc và
hai vị trí offset trên tập có một phòng công khai, chưa phải kiểm thử đầy đủ filter,
sort hoặc phân trang nhiều bản ghi. Các status ở phần hướng dẫn vẫn là mong đợi theo code.

Bộ seed, query xác minh và các bước kiểm tra tiếp theo nằm trong
[backend/seeds/README.md](../../backend/seeds/README.md). Các kết quả thật bên trên do
người dùng thực hiện và báo lại; agent không chạy lại seed/migration hay kết nối từ xa.

## Đề xuất query parameters

| Tham số | Kiểu, mặc định, kiểm tra |
| --- | --- |
| `limit` | integer, mặc định 20, từ 1 đến 100 |
| `offset` | integer, mặc định 0, từ 0 đến 10.000 |
| `sort` | `newest` (mặc định), `rent_asc`, `rent_desc` |
| `province`, `district` | text 1–100 ký tự, bỏ khoảng trắng đầu/cuối, so sánh bằng chính xác |
| `min_rent_vnd`, `max_rent_vnd` | số nguyên VND không âm, tối đa bigint PostgreSQL |
| `min_deposit_vnd`, `max_deposit_vnd` | số nguyên VND không âm, tối đa bigint PostgreSQL |
| `min_area_m2`, `max_area_m2` | số dương, tối đa 99.999.999,99; tối đa 2 chữ số thập phân; không NaN/Infinity |
| `availability` | text 1–100 ký tự, so sánh bằng; chưa tự đặt enum khi nhóm chưa có danh mục |
| `amenities` | lặp query key, tối đa 20 mục; từng mục 1–50 ký tự chữ/số/underscore/dấu cách/gạch ngang |

Các bộ lọc kết hợp AND. Với amenities, phòng phải chứa **tất cả** tiện ích đã gửi.
Các cặp min/max cho phép bằng nhau; min > max trả 422. Không nhận raw SQL/PostgREST
filter, sort column hoặc version ID. Tham số lạ trên endpoint danh sách bị từ chối 422.
Tiền thuê là tiền cơ bản, không tự cộng phụ phí. Cọc NULL không phải 0: khi dùng bộ lọc
cọc bằng số, những phòng chưa biết tiền cọc không được coi là miễn cọc.

`newest` sắp `published_at DESC`; hai kiểu rent sắp theo `rent_vnd ASC/DESC`.
Mọi kiểu đều dùng `listing_id ASC` để phá hòa, giúp thứ tự ổn định khi dữ liệu không đổi.
Đọc dư một bản ghi để tính `has_more`, không trả total. `offset` tiếp theo bằng offset
hiện tại cộng limit; không cộng số items vì có thể có phòng bị ẩn trong lúc đọc.
Khi dữ liệu thay đổi giữa các trang, offset có thể làm trùng/bỏ sót; chưa có cursor
hoặc snapshot nhiều request. Mức giới hạn offset và cách đổi sang cursor cần nhóm thống nhất.

## Đề xuất response JSON

Danh sách trống trả HTTP 200:

```json
{"items": [], "limit": 20, "offset": 0, "has_more": false}
```

Chi tiết trả trực tiếp object `Room`; phần tử `items` của danh sách dùng cùng schema.
Ví dụ dữ liệu giả để review, không phải dữ liệu trên Supabase dev:

```json
{
  "listing_id": "20000000-0000-0000-0000-000000000001",
  "title": "Phòng thử nghiệm",
  "description": "Nội dung công khai đã được duyệt",
  "province": "Đà Nẵng",
  "district": "Hải Châu",
  "rent_vnd": 3000000,
  "deposit_vnd": null,
  "area_m2": "20.50",
  "availability": "available",
  "available_from": null,
  "amenities": ["wifi", "parking"],
  "published_at": "2026-10-25T00:00:00Z",
  "images": [{"display_order": 0, "alt_text": "Ảnh phòng"}],
  "costs": [{
    "cost_type": "water",
    "disclosure_status": "unknown",
    "amount_vnd": null,
    "billing_period": "month",
    "notes": null
  }]
}
```

Diện tích dùng Decimal, xuất JSON **string**, không bảo đảm giữ số 0 cuối (`"20.5"`
cũng hợp lệ). VND xuất integer. `specified` bắt buộc amount không âm; unknown và
not_applicable giữ amount NULL; không tự thay bằng 0. `available_from` dạng YYYY-MM-DD
hoặc null; `published_at` là thời điểm duyệt của phiên bản công khai.

Không chọn/trả address_line, ward, latitude/longitude; cũng không trả landlord_id,
listing_version_id, version_number, phone, reviewer, ghi chú kiểm duyệt, audit hoặc
storage_path. Chỉ province/district là vị trí có cấu trúc trong response hiện tại.
Title/description/alt_text/notes là nội dung công khai tự do, vẫn cần được kiểm duyệt
để tránh tác giả tự chèn liên hệ hoặc địa chỉ chính xác vào văn bản.

**Ảnh chỉ có metadata thứ tự và alt_text.** Không có URL download/public/signed URL,
vì quyền bucket ảnh và cách phân phối ảnh chưa được xác minh/chốt. Không công khai
storage_path hoặc suy ra ảnh dùng bucket contracts. Nhóm cần chốt cách lấy URL trước
khi frontend có thể hiển thị ảnh. Không có thay đổi Storage trong tác vụ này.

## Dữ liệu và lỗi

- Router -> service -> repository -> Supabase client hiện có; endpoint sync chạy trong
  threadpool FastAPI. Client được tạo lazy khi thực sự truy vấn, không gọi mạng ở import.
- Tất cả việc tìm phòng đọc `public_room_versions`; view của migration 0001 lọc pointer
  hiện tại, approved, visible, không admin block. Không fallback sang bảng listings/versions.
- UUID path là **listing ID**. Không tìm thấy hoặc không công khai có cùng 404 và
  `RESOURCE_NOT_ACCESSIBLE`. ID không phải UUID có 422, không đọc database.
- Ảnh/phí đọc theo version IDs lấy từ kết quả view, không nhận IDs từ request.
  Batch cho cả trang, không truy vấn riêng từng phòng. Thứ tự ảnh theo display_order,
  phí theo cost_type. Chỉ chọn các cột cần dùng; response Pydantic tiếp tục whitelist.
- Đếm chính xác ảnh/phí để phát hiện PostgREST cắt response theo max-rows. Nếu bị cắt,
  trả 500 thay vì âm thầm trả snapshot thiếu ảnh/phí. Chưa có phân trang riêng cho children;
  cần chốt giới hạn ảnh/phí trên phiên bản và đo hiệu năng batch lớn.
- Sau khi lấy children, service đọc lại view để xác nhận cặp listing/version còn công khai.
  Phòng vừa ẩn/block/đổi phiên bản bị bỏ khỏi danh sách hoặc trả 404 ở chi tiết.
  `has_more` dựa trên truy vấn trang ban đầu; trang có thể ít items hơn limit.
  Các REST reads **không phải một transaction**; recheck giảm race, không bảo đảm snapshot
  tuyệt đối nếu trạng thái thay đổi sau lần kiểm tra cuối. Nếu yêu cầu nhất quán mạnh,
  nhóm cần thống nhất RPC đọc trong một statement/transaction bằng migration riêng.
- Lỗi mạng/timeout hoặc mã PostgREST kết nối không sẵn sàng (`PGRST000`–`PGRST003`)
  trả 503/`DEPENDENCY_UNAVAILABLE`. Nếu exception có structured status >=500 cũng trả 503.
  SDK không luôn giữ HTTP status trong APIError: lỗi schema/quyền backend, API chưa biết,
  response sai dạng hoặc disclosure không hợp lệ trả 500/`INTERNAL_ERROR`.
  Không chuyển lỗi database thành [] hoặc 404; lỗi child/recheck cũng làm request thất bại.
- Lỗi trả envelope `{error: {code, message, request_id, details: {}}}` như API contract.
  UUID request_id do server sinh. Không trả exception, body/header nhà cung cấp, URL,
  khóa hay giá trị đầu vào validation. Các tên mã lỗi mới là đề xuất cần nhóm xác nhận.

## Thử qua /docs (người vận hành tự chạy)

Mở PowerShell tại `backend`, dùng cấu hình ứng dụng đã thiết lập. Nếu trước đó đã tắt
dotenv để chạy test trong cùng terminal, có thể mở terminal mới; ứng dụng cần nạp được
cấu hình khi thử kết nối thật. Không in nội dung cấu hình hoặc khóa.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

1. Mở `http://127.0.0.1:8000/docs`; `/openapi.json` có schema response và query parameters.
2. Nhóm **rooms** -> `GET /api/v1/rooms` -> Try it out -> Execute. Khi chưa có dữ liệu,
   mong đợi 200 và items rỗng. Dev hiện đã được người dùng seed: lọc province=`[DEMO] Province`
   để cô lập bộ demo, mong đợi đúng Public room. Ghi lại HTTP status khi kiểm tra tiếp.
3. Thử limit=1, offset=0, rent_asc và min/max; thử limit=101 hoặc min > max để thấy 422.
   Với tiện ích lặp key: `/api/v1/rooms?amenities=wifi&amenities=parking`.
4. Thử detail bằng một UUID giả chưa tồn tại: 404; thử `not-a-uuid`: 422.
   Khi có tin thật đã duyệt công khai, dùng listing_id trả từ list để thử detail.
5. Kiểm tra `/health` vẫn trả `{"status":"ok"}`. API đọc phòng không yêu cầu JWT;
   endpoint liên hệ, ghi tin, upload và AI chưa được triển khai ở đây.

Các lệnh trên do người vận hành tự chạy; agent chưa kết nối Supabase hoặc đọc `.env` thật.
Không chạy lại migration/seed đã thành công hoặc thay đổi bucket chỉ để thử hai API này.

## Kiểm thử và phần chưa xác minh

Chạy từ `backend` bằng Python .venv, tắt dotenv cho tiến trình test:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m ruff check app check_supabase_connection.py diagnose_supabase_storage.py
.\.venv\Scripts\python.exe -m pip check
```

`app/tests/test_rooms.py` chạy HTTP FastAPI, service, repository và SDK Supabase thật
với `httpx.MockTransport`: **không gọi mạng**. Bao phủ danh sách trống, projection,
phân trang/sort/filter, validation, detail/404, giả lập phòng không công khai, lỗi API/mạng,
children sai phiên bản, recheck, disclosure và response bị cắt. Fake HTTP mô hình hóa
view để kiểm tra API dùng đúng nguồn; không chứng minh SQL view/grants/RLS thực thi đúng.

Người dùng đã xác nhận seed đầy đủ, query bốn phòng và các nội dung API có dữ liệu như
ghi ở đầu tài liệu. Chưa ghi nhận HTTP status của các lượt gọi sau seed từ terminal
và detail `abc`; các HTTP status nêu ở phần hướng dẫn là hành vi code/mong đợi.
Đã quan sát năm JSON filter/offset ở đầu tài liệu; chưa kiểm thử thực tế đầy đủ các bộ
lọc còn lại, sort hoặc phân trang nhiều bản ghi, hiệu năng query, PostgREST max-rows,
SQL smoke test, toàn bộ grants/RLS, chạy lại/xung đột seed, phân phối ảnh hoặc upload/download.
Ảnh trả về hiện chỉ là metadata, không có bằng chứng đã tải file. Lượt cập nhật tài liệu
này không chạy lại seed/migration, không gọi dịch vụ thật và không thay đổi logic backend.

Kết quả local ngày 2026-10-25: **105 test đạt**, gồm 51 test mới cho rooms; Ruff
(gồm cả hai script chẩn đoán Supabase) và pip check đạt. Pytest còn cảnh báo Starlette
deprecation và không ghi được cache do quyền thư mục. Không chạy migration/SQL smoke
test hoặc kết nối dịch vụ thật trong lượt triển khai API này.

Kiểm tra lại trước khi đóng gói API/demo ngày 2026-10-26: **113 test đạt** (gồm test
API và công cụ Auth qua HTTP giả lập); Ruff kiểm tra `app`, `scripts` và hai script
chẩn đoán đạt; pip check và git diff --check đạt. Vẫn còn hai cảnh báo Starlette/cache.
Không chạy lại seed/migration hoặc tạo/thay đổi dữ liệu từ xa trong lượt kiểm tra này.

## Cần nhóm thống nhất

1. Tên và mặc định query params, limit/offset hay cursor, giới hạn offset.
2. JSON list/detail chung, has_more không total, Decimal string và tên timestamp published_at.
3. Phạm vi địa chỉ công khai; giữ tỉnh/quận và không trả ward/địa chỉ/tọa độ cho đến khi chốt.
4. Danh mục/normalization tiện ích, availability và địa phương; semantics lọc contains-all.
5. Cách cấp URL ảnh, giới hạn ảnh/phí mỗi snapshot, image schema cuối cùng.
6. Mã lỗi đề xuất và mức nhất quán khi publication thay đổi giữa các REST reads.
