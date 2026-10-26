# Chuẩn bị dữ liệu phòng [DEMO] trên development

**Trạng thái cập nhật 2026-10-26:** người dùng đã chạy seed một DO block thành công
trên Supabase dev và kiểm thử query/API có dữ liệu như ghi bên dưới. Agent không chạy
seed hoặc tạo Auth user/dữ liệu từ xa. Đây là seed tùy chọn, **không phải migration**;
không sửa/chạy lại migration 0001 hoặc seed đã thành công để cập nhật tài liệu.

## 1. Những gì đã được thử thật

Theo người dùng báo lại khi backend kết nối `safenest-ai-dev`:

- Trước seed, `GET /api/v1/rooms`: **HTTP 200**, `items=[]`, limit=20, offset=0, has_more=false.
- Trước seed, detail bằng UUID không tồn tại: **HTTP 404**.
- Detail bằng `abc`: đã thấy envelope `VALIDATION_ERROR`, **chưa ghi nhận HTTP status**.
  Code và mock test mong đợi 422; cần ghi lại status khi thử thật lần sau.

Lượt kiểm thử sau seed do người dùng báo lại ngày **2026-10-26**:

| Kiểm tra | Kết quả đã quan sát |
| --- | --- |
| Seed một DO block | Chạy thành công trên Supabase dev |
| Query xác minh | Đủ bốn phòng; chỉ Public room có is_public=true |
| API danh sách | Đúng một phòng Public room |
| Detail Public room | rent=3000000, deposit=null, area=20.5; 2 ảnh metadata, 3 phụ phí |
| Detail Draft, Landlord hidden, Admin blocked | Cả ba trả RESOURCE_NOT_ACCESSIBLE |

Người dùng xác nhận thêm năm lượt gọi, tất cả lọc `province=[DEMO] Province`:

| Query parameters ngoài province | JSON đã quan sát |
| --- | --- |
| max_rent_vnd=2000000 | items=[] |
| min_rent_vnd=3000000 và max_rent_vnd=3000000 | Một Public room |
| max_deposit_vnd=0 | items=[]; không coi cọc NULL là 0 |
| limit=1, offset=0 | Một Public room, has_more=false |
| limit=1, offset=1 | items=[], has_more=false |

Năm kết quả trên chưa có HTTP status được ghi nhận. Chúng kiểm tra một phần filter
và offset khi chỉ có một phòng công khai; **chưa chứng minh sort hoặc phân trang nhiều
bản ghi đã được kiểm thử thực tế đầy đủ**.

**Chưa ghi nhận HTTP status từ terminal cho các lượt gọi sau seed.** RESOURCE_NOT_ACCESSIBLE
là mã ứng dụng, không phải bằng chứng đã quan sát HTTP 404. Các status 200/404/422 ở
phần hướng dẫn bên dưới là mong đợi theo code, chưa bổ sung thành kết quả xác minh thật
cho những lượt này. Ngoài năm JSON vừa ghi nhận, chưa kiểm thử thực tế đầy đủ các bộ
lọc còn lại, sort/phân trang nhiều bản ghi, SQL smoke test,
toàn bộ grants/RLS, chạy lại/xung đột seed hay upload/download. Không suy ra đầy đủ
quyền truy cập/rollback/idempotency từ một lần seed thành công. Cũng chưa có báo cáo riêng
về cách tạo Auth account hoặc toàn bộ field của query xác minh ngoài kết quả nêu trên.

Ngày 2026-10-26, người dùng báo thêm kết quả thử riêng trong SQL Editor: đoạn nhiều
câu lệnh `BEGIN; CREATE TEMP TABLE; INSERT; SELECT; ROLLBACK;` gặp 42P01 (không tìm
thấy bảng tạm), còn CREATE TEMP TABLE, INSERT và SELECT INTO STRICT trong cùng một
DO block chạy được. **Chưa xác định nguyên nhân SQL Editor; chưa có bằng chứng để
kết luận do pooling hoặc thay đổi phiên kết nối.** Thử nghiệm bảng tạm này là kết quả
riêng; seed đầy đủ một DO được người dùng xác nhận thành công ở lượt sau như bảng trên.

## 2. Tạo hai tài khoản thử riêng qua Supabase Auth

Phần này dành cho môi trường chưa có tài khoản demo. Dev đã seed thành công thì không
tạo lại tài khoản để cập nhật tài liệu hoặc tiếp tục thử API.

Không chọn user thật có sẵn, không lấy ngẫu nhiên hai UUID từ Auth Users và không
nâng role của tài khoản đang sử dụng. Seed chỉ nhận hai tài khoản mới có nhãn demo
trong `auth.users.raw_app_meta_data`, được đặt qua **Auth Admin API**; không tin nhãn
từ user_metadata vì người dùng có thể tự sửa. Không INSERT trực tiếp auth.users trên hosted.

Công cụ `backend/scripts/create_demo_auth_user.py` gọi đúng một lệnh Auth Admin
`create_user`, không list/update/upsert user. Email đã tồn tại sẽ gây lỗi, không
được chọn để nâng quyền. Công cụ không cấp application role và không đổi Auth role
`authenticated`; nhãn `safenest_demo_role` chỉ để SQL kiểm tra tài khoản chuyên dùng.

Chạy **sau khi tự xác nhận đúng project development**. Dùng hai địa chỉ email mới
dành riêng cho test; không dùng tài khoản cá nhân/thành viên đang làm việc. Script
đặt email_confirm=true, không gửi email xác nhận. Ví dụ dưới là email giả, thay
bằng email test mới phù hợp cấu hình Auth của project. Không lưu mật khẩu vào file/lệnh.

Từ `backend`, trong terminal riêng có cấu hình ứng dụng hoạt động (không tắt dotenv
nếu bạn dùng cấu hình từ `.env`), chạy từng lệnh một dòng:

```powershell
.\.venv\Scripts\python.exe -m scripts.create_demo_auth_user --role landlord --email demo-landlord@example.invalid --expected-host <DEV_HOSTNAME> --confirm-new-demo-user
.\.venv\Scripts\python.exe -m scripts.create_demo_auth_user --role admin --email demo-admin@example.invalid --expected-host <DEV_HOSTNAME> --confirm-new-demo-user
```

Thay `<DEV_HOSTNAME>` bằng hostname project development, không có https:// hay path;
không gõ nguyên dấu `< >`. Đối chiếu hostname từ Dashboard/project URL, không lấy từ
việc in khóa hoặc toàn bộ config. Script dừng trước khi gọi Auth nếu hostname không khớp.
Điều này ngăn dùng nhầm cấu hình, **không tự nhận biết project production nếu bạn nhập
sai hostname vào lệnh**. Chỉ người vận hành quyết định chạy sau khi xác nhận project.

Nhập mật khẩu mới hai lần (ẩn, ít nhất 12 ký tự; vẫn phải đáp ứng password policy của
Auth). Mỗi lệnh thành công chỉ in role demo và UUID mới. Ghi lại hai UUID khác nhau.
Nếu một lệnh lỗi hoặc mất kết nối, kiểm tra Dashboard -> Authentication -> Users
trước khi thử lại: Auth API có thể đã tạo user dù chưa nhận được response. Không
chạy lại cả hai lệnh một cách mù quáng. User đã tạo qua công cụ có hai app_metadata:

- `safenest_demo_set = safenest-rooms-v1`
- `safenest_demo_role = landlord` hoặc `admin`

Có thể tạo mới qua Dashboard/Auth Admin API khác, nhưng phải gắn đúng app_metadata
qua cơ chế quản trị Auth. Tạo user chỉ có user_metadata hoặc không có nhãn sẽ bị seed
từ chối. Không thêm nhãn vào user thật để vượt kiểm tra. Nếu project có trigger tự tạo
profile/role, seed có thể dừng vì thấy hoạt động bất ngờ; không xóa profile hay mở grant
để lách. Cần review riêng cơ chế đó trước.

## 3. Review rồi áp dụng seed riêng (người vận hành tự chạy)

1. Mở nguyên bản `backend/seeds/rooms_demo.sql`. Trong SQL Editor, tìm
   `INSERT INTO rooms_demo_config VALUES` gần đầu phần `BEGIN` **bên trong DO**.
   Chỉ sửa dòng cấu hình ngay sau đó trong bản dán ở SQL Editor:
   `('REPLACE_WITH_safenest-ai-dev', NULL, NULL)` thành environment `safenest-ai-dev`,
   UUID landlord mới và UUID admin mới, có dấu nháy cho từng UUID. Không đưa mật khẩu,
   khóa hay token vào SQL. **Giữ file trong repo ở dạng placeholder**: environment
   `REPLACE_WITH_safenest-ai-dev`, landlord/admin đều NULL. Nếu đã có hai tài khoản
   thử đúng nhãn, dùng lại UUID của chúng, không tạo lại tài khoản để sửa lỗi bảng tạm.
2. Trong Dashboard, xác nhận tên project và hostname đúng development. Mở SQL Editor
   với database owner (`postgres`). SQL seed đọc metadata Auth để xác nhận tài khoản,
   **không chèn/sửa auth.users**. Nó khởi tạo user_roles chỉ cho hai tài khoản mới được
   gắn nhãn; không thay đổi grants hoặc vô hiệu RLS/trigger. Vì service_role không có
   quyền ghi user_roles hay chỉ định ID listing/version, không chạy file này bằng service_role.
3. Review SQL rồi chạy **toàn bộ file**. Đây là thao tác tạo dữ liệu phát triển có chủ đích;
   agent chưa thực hiện thao tác này. Không chạy lại migration 0001 hoặc file SQL smoke
   test để seed project dev.
4. File seed chỉ có **một câu lệnh DO**. Cả bốn bảng tạm được tạo/nạp ở đầu BEGIN
   trong block, trước SELECT INTO STRICT và các kiểm tra nghiệp vụ. Advisory lock dùng
   PERFORM trong block và được giữ đến hết transaction. Không có BEGIN/COMMIT bên ngoài
   hoặc câu lệnh bên ngoài DO phụ thuộc bảng tạm. Một câu lệnh DO là nguyên tử: lỗi
   không bị bắt/nuốt sẽ hủy toàn bộ role và dữ liệu phòng do lần seed đó thay đổi;
   block không có EXCEPTION handler hay COMMIT/ROLLBACK nội bộ. Bảng tạm vẫn ON COMMIT DROP.
   Không tách/chạy riêng các phần CREATE/INSERT/SELECT bên trong block. Đọc thông báo đã được viết cố định;
   không gửi khóa/token hay dữ liệu tài khoản thật vào chat khi báo lỗi.
5. Nếu thành công, DO phát NOTICE tạo bộ demo; nếu bộ cũ nguyên vẹn thì NOTICE bỏ qua.
   DO không trả result set từ bảng tạm. Sau thành công, chạy **riêng** file chỉ đọc
   `backend/seeds/rooms_demo_verify.sql` trong một query SQL Editor mới để xem bốn phòng
   từ bảng/view lâu dài; không cần cùng session hay bảng tạm của seed.
   Không upload ảnh hoặc tạo/chỉnh bucket. Các path `demo-metadata-only/...` chỉ là
   **metadata giả, không trỏ tới file có thật**, không được dùng để thử download.

Tạo listing/version/child ban đầu dùng owner và ID cố định; trigger vẫn hoạt động.
Version luôn khởi tạo draft; ảnh/phí được thêm trước submit. Sau đó seed gọi RPC
`submit_listing_version`, `moderate_listing_version` và `set_listing_admin_block`
hiện có, để phê duyệt/pointer/block/audit đúng giao dịch. Không cập nhật trực tiếp
status approved hoặc admin block. Phòng draft cố ý visible nhưng chưa có public pointer.

### Đọc kết quả xác minh riêng

`rooms_demo_verify.sql` chỉ có SELECT/CTE trên các UUID demo cố định và dữ liệu lâu dài;
không tạo/sửa dữ liệu, không gọi RPC. Nó luôn liệt kê bốn ID dự kiến, kể cả khi thiếu dữ
liệu. Mong đợi `fixture_state=present` cho cả bốn dòng và:

| Đuôi listing | version_status | landlord_visibility | admin_blocked | is_public | image_count | cost_count |
| --- | --- | --- | --- | --- | --- | --- |
| 000001 | approved | visible | false | true | 2 | 3 |
| 000002 | draft | visible | false | false | 1 | 1 |
| 000003 | approved | hidden | false | false | 0 | 0 |
| 000004 | approved | visible | true | false | 0 | 0 |

Nếu `missing_listing`, `missing_version`, `marker_mismatch` hoặc giá trị khác dự kiến,
dừng để kiểm tra, không tự sửa dữ liệu hoặc bỏ các guard của seed. SELECT này là kiểm
tra trạng thái lưu lại, không thay thế toàn bộ kiểm tra ownership/audit/xung đột trong seed.

### Lấy SQL nguyên bản

Trong VS Code Explorer, nhấp phải `rooms_demo.sql` -> Reveal in File Explorer để gửi
file `.sql` nguyên bản cho reviewer. Để chạy trong SQL Editor: mở file bằng editor
text của VS Code, Ctrl+A rồi Ctrl+C toàn bộ và dán vào query mới; không copy từ bản
render Markdown/chat, không thêm code fence hoặc backslash trước dấu chấm/dấu sao.
Chỉ điền environment/hai UUID ở bản dán, chọn đúng project dev và chạy nguyên DO.
File `rooms_demo_verify.sql` được mở/copy tương tự, nhưng chạy **sau**, trong query riêng.

## 4. Chạy lại và phát hiện xung đột

- UUID riêng được liệt kê bên dưới, marker nội dung `[DEMO] safenest-rooms-v1`,
  nhãn Auth và account ownership được kiểm tra; chỉ có prefix [DEMO] là chưa đủ.
- Hai tài khoản không được có profile, role khác hoặc hoạt động phòng/kiểm duyệt ngoài
  bộ demo. Lần tạo mới không chấp nhận application role đã tồn tại.
- Chạy lại bộ nguyên vẹn: kiểm tra đủ 4 listing/version, nội dung/trạng thái/pointer,
  children và 7 audit events, rồi **bỏ qua không ghi**, không thêm role/audit trùng.
- Nếu ID thuộc dữ liệu khác, thiếu một phần, có thêm phiên bản/child, nội dung/trạng thái
  đã bị chỉnh hoặc tài khoản có vai trò/hoạt động ngoài dự kiến: **dừng**, không upsert,
  không xóa và không sửa snapshot bất biến. Không tự sửa lại block/visibility.
- Advisory lock tuần tự hóa hai lần chạy seed này. Không thay thế kiểm thử cạnh tranh
  với mọi tác vụ business khác; không sửa dữ liệu demo đồng thời khi đang seed.
- Auth creation là bước độc lập trước transaction SQL. Nếu seed lỗi, hai Auth account
  mới vẫn còn; không tự động xóa hay tái sử dụng user thật để thay thế.

Lần tạo seed đã được người dùng xác nhận thành công trên PostgreSQL của Supabase dev.
Riêng tính chạy lại/xung đột hiện **mới được review tĩnh SQL**, chưa có kết quả kiểm thử thực tế.
Khi có database local dùng thử, cần áp dụng 0001 ở đó, tạo hai user qua Auth local,
chạy seed hai lần; lần hai phải không tăng số dòng. Thử xung đột/đổi marker trong
transaction trên local, seed phải lỗi và không thay đổi dữ liệu khác. Không dùng dev
hosted để thử phá dữ liệu/trigger hoặc thử ID xung đột.

## 5. Bốn phòng và ID để thử API

| Đuôi listing ID | Title | Version | Visibility | Block | Detail mong đợi |
| --- | --- | --- | --- | --- | --- |
| `000001` | [DEMO] Public room | approved | visible | không | 200 |
| `000002` | [DEMO] Draft room | draft | visible | không | 404 |
| `000003` | [DEMO] Landlord hidden room | approved | hidden | không | 404 |
| `000004` | [DEMO] Admin blocked room | approved | visible | có | 404 |

Listing UUID đầy đủ lần lượt là `de000000-0000-4000-8000-000000000001` đến
`de000000-0000-4000-8000-000000000004`. Version ID tương ứng có đuôi 000101–000104;
**không dùng version ID để gọi detail**.

Giữ backend chạy, mở `/docs` hoặc URL dưới đây trên `http://127.0.0.1:8000`:

Các bước sau là checklist/mong đợi để kiểm tra tiếp. Nội dung list/detail đã quan sát
được ghi riêng ở mục 1; HTTP status và các bộ lọc/sort/phân trang chưa ghi nhận đầy đủ.

1. `GET /api/v1/rooms?province=%5BDEMO%5D%20Province`
   -> 200, đúng một item `[DEMO] Public room`, has_more=false. Nếu dev chỉ có bộ seed,
   list không filter cũng chỉ có item này; nếu có dữ liệu khác thì lọc tỉnh demo để cô lập.
2. `GET /api/v1/rooms/de000000-0000-4000-8000-000000000001`
   -> 200, rent_vnd=3000000, deposit_vnd=null, area_m2 là string tương đương 20.50,
   2 ảnh metadata thứ tự 0/1, alt_text bắt đầu `[DEMO] Public image`. Phí theo cost_type:
   electricity specified=3500, parking not_applicable=null, water unknown=null.
   Không có `[DEMO] Draft image`, `draft_only`, storage_path, version ID, contact, địa chỉ
   chi tiết/tọa độ hoặc dữ liệu kiểm duyệt trong JSON.
3. Gọi detail các listing đuôi 000002/000003/000004 -> cùng 404/RESOURCE_NOT_ACCESSIBLE.
4. `GET /api/v1/rooms?province=%5BDEMO%5D%20Province&min_rent_vnd=3000000&max_rent_vnd=3000000`
   -> một phòng công khai. Đổi max_rent_vnd=2000000 (bỏ min) -> items=[] dù phòng draft/
   hidden có giá thấp hơn. Không được thấy các phòng bị lọc bởi view.
5. Cùng bộ lọc tỉnh: `min_area_m2=20&max_area_m2=21`, `availability=available`,
   `amenities=wifi&amenities=parking` -> một item; `amenities=balcony` -> items=[].
6. Cùng bộ lọc tỉnh: `max_deposit_vnd=0` hoặc `min_deposit_vnd=0` -> items=[] vì phòng
   công khai có cọc NULL. Không thay NULL thành 0 hoặc để phòng draft có cọc 0 lọt ra.
7. Cùng bộ lọc tỉnh: limit=1, offset=0 -> một item, has_more=false; offset=1 -> items=[],
   has_more=false. sort=rent_asc, rent_desc, newest đều chỉ có phòng công khai.
   **Một item chưa chứng minh được thứ tự nhiều phòng**; mock tests đã có nhiều bản ghi.
   Không tự thêm phòng công khai thứ hai ngoài bộ dữ liệu này.
8. Gọi detail `/api/v1/rooms/abc`, ghi lại cả HTTP status và envelope; code/mock test
   mong đợi 422/VALIDATION_ERROR. Không ghi là đã đạt cho đến khi thử thật.

Ghi lại thời điểm, status HTTP, bộ lọc và các field cần kiểm tra; không chụp/in khóa,
headers auth hoặc nội dung `.env` khi gửi kết quả review.

## 6. Kiểm tra local, không tạo user/dữ liệu thật

Từ `backend`:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m ruff check app scripts check_supabase_connection.py diagnose_supabase_storage.py
.\.venv\Scripts\python.exe -m pip check
```

Test công cụ Auth dùng SDK thật với HTTP giả lập, kiểm tra create-only, không update
email đã tồn tại, hostname/confirmation/password guard và không lộ exception/password.
Test API hiện có cũng dùng HTTP giả lập. Chưa có PostgreSQL/Docker/Supabase CLI trong
PATH để thực thi seed hay kiểm tra idempotency/trigger/RLS bằng database local.

Kết quả local của lượt chuẩn bị trước: **113 test đạt**, gồm 8 test mới cho công cụ chuẩn bị Auth;
Ruff (gồm scripts), pip check và git diff --check đạt. Còn hai cảnh báo cũ về
Starlette deprecation và quyền ghi pytest cache. Các test đều dùng mock, không tạo
tài khoản hoặc dữ liệu từ xa. Tại thời điểm chạy các test đó, SQL seed chỉ được agent
review tĩnh; kết quả seed thật do người dùng báo lại sau đó được ghi ở mục 1.

Lượt sửa ngày 2026-10-26: kiểm tra tĩnh xác nhận một DO duy nhất chứa cả bốn bảng tạm,
placeholder cấu hình còn nguyên, advisory lock dùng PERFORM, không có câu lệnh bên ngoài
đọc bảng tạm và không thêm EXCEPTION handler. Phần kiểm tra nghiệp vụ/RPC sau khi nạp
bảng tạm được đối chiếu giữ nguyên; git diff --check cho các file thuộc sửa đổi đạt.
Agent không chạy lại Python tests vì chỉ đổi SQL/tài liệu; chưa có PostgreSQL local để
chạy seed hoặc SELECT xác minh. Sau lượt sửa đó, người dùng đã chạy seed một DO và
query xác minh trên dev thành công; điều này không thay thế SQL smoke test hoặc kiểm
thử đầy đủ grants/RLS, chạy lại/xung đột và rollback.

Lượt cập nhật kết quả thủ công chỉ sửa tài liệu, không chạy lại seed/migration hoặc
sửa logic đang hoạt động. Kiểm tra tài liệu và dữ liệu nhạy cảm không thay thế kiểm
thử chức năng còn thiếu.

Kiểm tra lại trước khi đóng gói API/demo ngày 2026-10-26: **113 test đạt**, Ruff gồm
`scripts`, pip check và git diff --check đạt; vẫn còn cảnh báo Starlette/cache.
Dòng cấu hình SQL được đưa về placeholder, không đưa UUID tài khoản điền local vào
commit. Chỉ kiểm tra tĩnh seed hiện tại; không chạy lại seed/migration hay Auth API thật.
