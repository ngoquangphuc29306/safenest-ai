# Phase III-H4.3: PostgREST timeout verification (local, HTTP thật)

Phạm vi: DB và PostgREST **local** (Supabase CLI). Không truy cập Supabase Cloud, không gọi Gemini, không apply 0018, không đổi
`service_role`/JWT model, không sửa migration 0014–0017, không bật HNSW. Mọi đối tượng thử nghiệm là synthetic và đã được gỡ.
Nhãn: **[HTTP]** = đo qua HTTP thật tới PostgREST local; **[LIVE]** = chưa làm (Supabase Cloud).

## Kết luận ngắn

1. **Chỉnh lại H4.2:** `SET statement_timeout` ở mức hàm **có hiệu lực qua PostgREST** (hủy ở 1,02 s, SQLSTATE 57014), dù không hiệu lực trong phiên SQL trực tiếp (H4.2). Kết luận trước đó "0018 sẽ không bảo vệ RPC qua PostgREST" là suy luận sai.
2. **Pre-request hook cũng hiệu lực** và hủy đúng thời điểm (1 s / 3 s / 5 s), giới hạn theo đường dẫn RPC.
3. **Phát hiện mới:** request `service_role` qua PostgREST **đã bị giới hạn 8 s** theo mặc định local (kế thừa `statement_timeout=8s` của `authenticator`). "Không có timeout" không phải là trạng thái hiện tại.
4. PostgreSQL **không** hủy truy vấn khi client HTTP bỏ cuộc: truy vấn mồ côi chạy tiếp tới hết (≈ 6 s trong thử nghiệm) -> giới hạn phía server là cần thiết.
5. Một timeout bị hủy trả lỗi (HTTP 500, 57014) và được repository chuyển thành `LegalVectorStoreError(DATABASE_RETRY_EXHAUSTED)`; **không** bị nuốt thành kết quả thành công.

## 1. Môi trường PostgREST local

| Mục | Giá trị |
|---|---|
| Docker / CLI | Docker 29.9.2, Supabase CLI 3.0.0 |
| Dịch vụ chạy | `supabase_db` (PostgreSQL 17.11, pgvector 0.8.2), `supabase_rest` (**PostgREST 16.5**, image `postgrest:v16.5`), `supabase_kong` (cổng `127.0.0.1:54321`). Chỉ khởi động 3 dịch vụ này (`supabase start -x ...`), không reset DB, không chạy lại migration (31 bảng `public` vẫn nguyên) |
| Endpoint | `http://127.0.0.1:54321/rest/v1` (script từ chối mọi host không phải loopback) |
| Xác thực | Token HS256 ngắn hạn cho role `service_role`, ký bằng khóa `oct` trong cấu hình JWT của **chính PostgREST local** (đọc trong tiến trình, không in/lưu); đúng là JWT `service_role` mà local stack chấp nhận, không tạo role/credential mới |
| Role (rolconfig) | `anon`: `statement_timeout=3s`; `authenticated`: `8s`; `authenticator`: `8s`, `lock_timeout=8s`; `service_role`: không đặt riêng; `supabase_auth_admin`, `supabase_storage_admin`: không có timeout hay `pgrst.*` |
| Hook ban đầu | `pgrst.db_pre_request` chưa đặt |

## 2. Các phương án đã thử [HTTP]

Hàm synthetic dùng `pg_sleep`. "Hủy" = HTTP 500, `code 57014`, `canceling statement due to statement timeout`.

| # | Phương án | Kết quả | Thời điểm |
|---|---|---|---:|
| A | Không đặt gì: `sleep(3)` | hoàn tất, HTTP 200 | 3,06 s |
| A' | Không đặt gì: `sleep(10)` | **bị hủy bởi mặc định 8 s của `authenticator`** | 8,02 s |
| B | Function-level `SET statement_timeout='1s'`, `sleep(3)` | **bị hủy** (đối chứng âm tính ở psql nay dương tính qua HTTP) | 1,02 s |
| C | Pre-request hook, đường `/rpc/..._1s`, `sleep(3)` | **bị hủy** | 1,05 s |
| C | Hook `_3s`, `sleep(10)` | **bị hủy** | 3,01 s |
| C | Hook `_5s`, `sleep(10)` | **bị hủy** | 5,01 s |
| D | Hook bật, RPC ngoài danh sách, `sleep(3)` | hoàn tất (không bị ảnh hưởng) | 3,03 s |
| E | Timeout cấp phiên/giao dịch hợp lệ khi hook không chạy | không cần thử vì C đạt |

Cơ chế của B (xác định bằng `pg_stat_statements`): PostgREST gửi một câu lệnh **prelude riêng**
`select set_config('search_path',...), set_config('role',...), ..., set_config($8,$9,true)` — biến thể có thêm đúng một `set_config`
khi hàm có `proconfig` — rồi mới chạy câu lệnh gọi RPC. Vì `statement_timeout` được đặt ở câu lệnh **trước**, nó có hiệu lực
(giống V4/V5 của H4.2). Đây là hành vi của PostgREST 16.5, **không** áp dụng cho truy vấn SQL trực tiếp.

## 3. Hook với RPC Legal RAG thật [HTTP]

Fixture synthetic được **commit** tạm thời (2.000 vector ngẫu nhiên, namespace `a`x64; đã xóa). Ba RPC thật **không bị sửa**; hook chỉ đọc giá trị từ bảng thử nghiệm.

| Timeout do hook đặt | `legal_rag_search` | `legal_rag_lexical_search` | `legal_rag_exact_lookup` |
|---|---|---|---|
| `0` (không giới hạn) | 200, 40 hàng | 200, 40 hàng | 200, 0 hàng |
| `2ms` | **57014**, 66 ms | **57014**, 64 ms | **57014**, 69 ms |
| `3s` | 200, 40 hàng, 104 ms | 200, 40 hàng, 24 ms | 200, 0 hàng, 48 ms |
| `5s` | 200, 40 hàng, 110 ms | 200, 40 hàng, 30 ms | 200, 0 hàng, 63 ms |

Cảnh báo: giá trị `0` **xóa luôn** giới hạn 8 s mặc định. Một hook thật không được phép sinh `0`.

Repository production (`SupabaseLegalVectorRepository`, client dựng bằng `build_bounded_client` với timeout 2/2/5/1 s, `max_attempts=2`):

| Timeout | Kết quả | Số lần gọi RPC | Thời gian |
|---|---|---:|---:|
| `2ms` | `LegalVectorStoreError(DATABASE_RETRY_EXHAUSTED)`; log `sqlstate 57014, category timeout, retryable` | 2 | 335 ms |
| `5s` | trả 40 hàng | 1 | 92 ms |

Lỗi không bị coi là kết quả rỗng/thành công; AI core nhận lỗi dịch vụ -> cờ `RETRIEVAL_SERVICE_UNAVAILABLE` -> báo cáo `needs_attention` (H2), không phải `completed`.

## 4. SQLSTATE, thời điểm hủy, server vs client

- PostgreSQL hủy: HTTP 500 + JSON `{"code":"57014","message":"canceling statement due to statement timeout"}`; thời điểm sát giá trị đặt (trễ 10–50 ms).
- Timeout phía client (httpx `ReadTimeout`) **không có mã** và xảy ra ở phía bên kia dây: test đối chiếu client timeout 0,5 s với `sleep(6)` -> client báo `ReadTimeout` ở 0,51 s nhưng **truy vấn vẫn `active` trên server đến ≈ 5,9 s**. Kong/PostgREST không hủy truy vấn khi client ngắt.
- Hệ quả: nếu timeout server > read timeout của client (5 s), phần chênh lệch là thời gian truy vấn mồ côi, và lần thử lại có thể chạy đồng thời.

## 5. Connection pooling và rò rỉ cấu hình

- Hook và cài đặt hàm dùng `set_config(..., true)` (trong giao dịch), và PostgREST bọc mỗi request trong một giao dịch -> giá trị tự trả về khi giao dịch kết thúc.
- [HTTP] 15 vòng xen kẽ (request bị hủy rồi `probe` không có hook) cho **15/15 lần `probe` thấy `8s`** (mặc định), trên **1 backend pid** (kết nối được dùng lại); 8 request song song (4 bị hủy 1 s, 4 hoàn tất 3 s) không ảnh hưởng nhau.
- Giới hạn của bằng chứng: chưa thử áp lực pool (số request > kích thước pool), chưa dùng Supavisor/pgbouncer (tắt). Hook phải luôn dùng `is_local = true`; dùng `false` sẽ làm rò rỉ.

## 6. Ảnh hưởng tới Auth, Storage, ingestion, RPC khác

| Thành phần | Kết quả |
|---|---|
| Cài đặt hook | `ALTER ROLE authenticator SET pgrst.db_pre_request`: chỉ PostgREST đọc `pgrst.*`; đã hoàn tác (rolconfig về đúng như ban đầu) |
| Đọc bảng qua REST (`legal_rag_namespaces`) với hook bật | 200 [HTTP] |
| RPC khác (`legal_rag_storage_info`, đường ingestion không bị giới hạn) với hook bật và sau khi gỡ | 200 [HTTP] |
| GoTrue / Storage | **không chạy** (đã tắt), nên **chưa kiểm bằng HTTP**. Chúng kết nối bằng role riêng (`supabase_auth_admin`, `supabase_storage_admin`) không mang `pgrst.*` hay statement_timeout của `authenticator`. Đây là suy luận từ cấu hình, mức BLOCKED |
| Hook là hàm chạy cho **mọi** request PostgREST | chi phí nhỏ nhưng phạm vi rộng; lỗi trong hàm làm hỏng mọi request (fail-closed nhưng blast radius lớn) |
| Phương án function-level | chỉ ảnh hưởng đúng ba hàm; mất khi `CREATE OR REPLACE` không giữ `SET`; rơi về mặc định 8 s |

## 7. Đề xuất cấu hình cho MVP (chưa áp dụng)

**Phương án ưu tiên: function-level `ALTER FUNCTION ... SET statement_timeout` trên ba RPC đọc (tức 0018 đã sửa lại giá trị), vì:** phạm vi nhỏ nhất, không đổi cấu hình
nền tảng, không thêm hàm chạy cho mọi request, có hiệu lực qua PostgREST (đã đo trên hàm synthetic). Hook là phương án dự phòng nếu không muốn ràng buộc vào `proconfig`.
Cả hai **chưa được áp dụng cho hàm thật**; việc kiểm chứng trên chính ba hàm thật cần áp dụng lên DB local (yêu cầu bạn cho phép, vì ràng buộc cấm apply 0018).

Ngưỡng (đối chiếu client read 5 s, retrieval timeout 10 s, `max_attempts=2`):

| Ngưỡng server | Đánh giá |
|---|---|
| **3 s (khuyến nghị)** | thấp hơn read timeout 5 s với 2 s dư -> PostgreSQL hủy trước và client nhận JSON 57014 (mã rõ ràng), không có truy vấn mồ côi; tối đa 2 lần x 3 s = 6 s DB < 10 s retrieval timeout |
| 5 s | trùng đúng read timeout 5 s -> chạy đua (client `ReadTimeout` không mã hoặc 57014 tùy thời điểm); 2 lần x 5 s = 10 s = retrieval timeout, parent có thể bỏ cuộc đúng lúc lần 2 kết thúc |
| 8 s (mặc định hiện có) | lớn hơn read timeout 5 s -> truy vấn mồ côi tối đa 3 s |

Lưu ý: chưa biết thời gian thật của truy vấn trên corpus thật. Nếu exact scan thật vượt 3 s thì retrieval sẽ lỗi (fail-closed -> `needs_attention`); điều chỉnh sau khi có benchmark corpus.
Fail-closed/namespace/provenance/lease: không thay đổi (timeout là một lỗi dịch vụ như mọi lỗi DB khác; RPC vẫn kiểm namespace trong SQL; broker vẫn bắt buộc fence).

## 8. File thay đổi

| File | Loại |
|---|---|
| `backend/scripts/h43_postgrest_timeout_experiment.py` | mới (chỉ loopback; `matrix`) |
| `backend/migrations/drafts/tests/h43_postgrest_timeout_setup.sql` / `_teardown.sql` | mới (đối tượng synthetic `h43_*` + hook thử nghiệm; hoàn tác được) |
| `backend/migrations/drafts/tests/h43_legal_fixture_setup.sql` / `_teardown.sql` | mới (2.000 vector synthetic, xóa theo `H43-DOC`) |
| `backend/app/tests/test_postgrest_timeout_experiment.py` | mới (14 test) |
| `backend/migrations/drafts/0018_..._PROPOSAL.sql` | sửa comment (H4.3 correction), vẫn chưa duyệt/apply |
| `docs/backend/AI_INTEGRATION_PHASE3H4_2_LOCAL_DB_VALIDATION.md` | thêm ghi chú đính chính |
| `docs/backend/AI_INTEGRATION_PHASE3H4_3_POSTGREST_TIMEOUT.md` | mới |

Không đổi: code ứng dụng trong `app/`, migration 0014–0017, AI core, `AI_PIPELINE.md`, `.mcp.json`. Tập lệnh khai thác token nằm ngoài repo (thư mục tạm của job).

## 9. Test targeted

| Nhóm | Lệnh | Exit | Thời gian |
|---|---|---:|---:|
| Thử nghiệm HTTP (ma trận) | `python -m scripts.h43_postgrest_timeout_experiment matrix` | 0 | 32,7 s |
| Phụ trợ HTTP (orphan, RPC thật, repository) | script tạm | 0 | ≈ 25 s |
| Setup / teardown SQL | `psql -v ON_ERROR_STOP=1 -f` | 0 / 0 | < 1 s |
| Fixture Legal RAG setup | `psql -f` | 0 | 6,9 s |
| Python (ACL hardened): `test_postgrest_timeout_experiment`, `test_legal_rag_database_safety`, `test_real_legal_rag_preflight` | pytest | 0 | **54 passed**, 19,7 s |
| Ruff / compileall / pip check / `git diff --check` | | 0 | |

Full suite **không chạy**; không tuyên bố regression-free toàn bộ. Không chạy lại HNSW benchmark, không tạo vector lớn (2.000 vector, đã xóa).
Trạng thái DB sau khi dọn: `authenticator` đúng rolconfig ban đầu, 0 hàm `h43`, 0 hàng Legal RAG, 31 bảng `public`, PostgREST vẫn trả 200 sau khi gỡ hook.

## 10. Blocker và Go / No-Go

Blocker:
1. Chưa kiểm trên **ba hàm Legal RAG thật** (cần cho phép áp dụng lên DB local; hiện chỉ có hàm synthetic và hook).
2. Chưa kiểm **Supabase Cloud**: mặc định `authenticator 8s`, phiên bản PostgREST và việc nền tảng có áp dụng function settings giống local hay không. [LIVE]
3. GoTrue/Storage chưa được chạy để kiểm bằng HTTP.
4. Chưa thử áp lực pool, Supavisor/pgbouncer.
5. Thời gian thật của exact scan trên corpus thật chưa biết (quyết định ngưỡng 3 s).

**Khuyến nghị cho H5: GO có điều kiện** cho công việc offline/local (cho phép áp dụng thử 0018 đã sửa lên DB local và chạy lại trên ba hàm thật; sau đó quyết định). **NO-GO** cho mọi thao tác trên DB cloud hoặc bật worker thật cho đến khi owner duyệt các điểm dưới đây.

Quyết định cần owner:
1. Chọn function-level (0018 sửa lại) hay hook; và ngưỡng 3 s hay giá trị khác.
2. Cho phép áp dụng thử lên DB local để kiểm chứng trên ba hàm thật.
3. Cho phép đối chiếu mặc định timeout của Supabase Cloud bằng truy vấn chỉ đọc (cần xác định project trước, theo AGENTS.md).
4. Có cần kiểm thử Auth/Storage bằng cách khởi động thêm dịch vụ (sẽ phải `supabase stop` và start lại).
5. Giữ hay dừng các container local (`supabase stop`).

Dừng tại checkpoint, chưa bắt đầu H5.
