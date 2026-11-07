# Phase III-H5-B.1a — Phân tích kết quả STOP của Cloud HTTP Gate

Ngày: 2026-11-06 · Nhánh `feat/ai-legal-rag-integration` · HEAD `9908543` · Dự án DevelopmentRAG `fntbymywgrjrdghqmixp`.

Phân tích **chỉ trên dữ liệu đã có** (`E:\SafeNest-Backups\DevelopmentRAG\h5b1a-cloud-http-gate\result.json`, ghi lúc 09:47 giờ máy, và số liệu local rehearsal). Không gửi request Cloud nào (kể cả MCP), không sửa SQL/migration/index, không migration, không khóa, không Gemini. Ngưỡng p95 1.500 ms **không** được nới.

Nhãn: `ĐÃ XÁC MINH` (số đo/tính toán trực tiếp từ dữ liệu), `SUY LUẬN` (rút ra từ dữ liệu, có giả định nêu rõ), `GIẢ THUYẾT` (chưa có bằng chứng).

## 1. Dữ liệu

| RPC (30 request tuần tự, HTTP 200 cả 30) | p50 | p95 | max | rows_min | Local p50 / p95 / max |
|---|---|---|---|---|---|
| lexical_search | 363 | **1.521** | 2.869 | 16 | 116–126 / 235–239 / 247–257 |
| exact_lookup | 260 | 523 | 529 | 33 | 10–11 / 68–80 / 87–94 |
| search (exact scan) | 272 | 531 | **2.943** | 40 | 84–89 / 131–140 / 140–146 |

Verdict của công cụ: `STOP: p95 above threshold` (đúng: lexical 1.521 > 1.500). Không timeout, không lỗi, 90/90 HTTP 200. Cloud chưa áp dụng 0018 trong lúc đo (ĐÃ XÁC MINH ở preflight; không có thay đổi sau đó).

## 2. Cách tính p95 và request nào tạo spike

- Công cụ dùng nearest-rank: chỉ số `ceil(0,95·30) − 1 = 28`, tức **giá trị lớn thứ hai** của 30 mẫu (ĐÃ XÁC MINH trong `percentile()`, giống script local).
- Hệ quả (ĐÃ XÁC MINH): lexical có **ít nhất 2 request ≥ 1.521 ms** (cái 29 = 1.521 và cái 30 = 2.869); dense có **đúng 1 spike** (max 2.943, mẫu thứ hai ≤ 531 nên không ảnh hưởng p95); exact không có spike.
- Với n = 30, p95 chỉ là mẫu lớn thứ hai: **một** spike thì PASS, **hai** spike thì FAIL. Kết luận cổng rất nhạy với số mẫu nhỏ, nhưng định nghĩa này đã được thống nhất từ trước, nên **verdict STOP đứng vững**. (Nội suy tuyến tính sẽ cho số khác; không dùng để đổi verdict.)
- Công cụ chỉ lưu số tổng hợp. **Không có dữ liệu từng request** → không thể biết spike là request thứ mấy, có phải request đầu tiên (kết nối lạnh), có lặp theo từ khóa hay không. Đây là thiếu sót công cụ cần sửa trước lần đo sau (mục 8). Thứ tự chạy cố định: lexical (1–30) → exact (31–60) → dense (61–90), nên spike dense (≥ request 61) **không** thể là kết nối lạnh đầu tiên.

## 3. Nguyên nhân

### Đã có bằng chứng (SUY LUẬN từ số đo)
1. **Có một "sàn" độ trễ ngoài DB ≈ 250 ms.** Exact lookup: local p50 10 ms nhưng Cloud p50 260 ms, cùng dữ liệu (hash full-match) và truy vấn nhẹ. Phần chênh ≈ 250 ms khó đến từ PostgreSQL → là mạng + TLS + gateway + PostgREST. Max exact (529 ≈ 2× p50) cho thấy khối đó ổn định. Giả định: truy vấn exact nhẹ đủ để coi DB chiếm không đáng kể.
2. **Phần thân của lexical và dense gần với local.** Trừ sàn 250 ms: lexical ≈ 110 ms (local 116–126), dense ≈ 20–50 ms (local ≈ 85; chênh lệch do ước lượng sàn thô). Nghĩa là p50 không cho thấy DB Cloud chậm hơn rõ rệt; **vấn đề nằm ở đuôi**, không ở trung vị.
3. **Spike ≈ 2,9 s không giống nhau giữa các RPC bị ảnh hưởng và không xuất hiện ở exact.** Hai giá trị lớn nhất (2.869 và 2.943) cách nhau 74 ms, khác RPC, khác khối thời gian → gợi ý **một cơ chế chung** (hạ tầng/mạng) hơn là chi phí riêng của câu truy vấn. Đây là gợi ý, không phải chứng minh.
4. **Truy vấn lexical có chi phí phụ thuộc số dòng khớp** (EXPLAIN preflight: 200 dòng khớp, index chỉ 8 ms nhưng recompute `ts_rank`/detoast mất ~400 ms). Nhưng local, cùng 10 từ khóa và cùng dữ liệu, p95 chỉ 239 ms, max 257 → **từ khóa không có đường bệnh lý** trên cùng phần cứng. Giả thuyết "từ khóa nào đó tự nó chậm" không được dữ liệu ủng hộ.

### Chưa chứng minh (GIẢ THUYẾT, xếp theo mức hợp lý)
| Giả thuyết | Ủng hộ | Chống/thiếu | Cách phân biệt |
|---|---|---|---|
| Hạn chế CPU/IO của gói Free (burst, noisy neighbor) | EXPLAIN preflight: seq scan 5.548 dòng 542 ms, planning 14–38 ms (chậm hơn local nhiều) | Không có đồ thị CPU/IO | Dashboard Reports lúc ~09:4x; `pg_stat_statements` max/stddev |
| Gián đoạn mạng/gateway giữa client và edge (retransmit, định tuyến) | Sàn 250 ms cho thấy đường dài; spike dạng "một lần" | TCP retransmit đầu của Windows ≈ 3 s → sẽ ≥ 3.000, còn 2,87–2,94 s dưới ngưỡng đó | Log từng request, thời gian TCP/TLS, log edge của Supabase |
| Kết nối lạnh/TLS lại (keep-alive bị đóng) | Có thể giải thích request đầu của lexical | Không giải thích spike dense (≥ request 61) | Ghi cờ "kết nối mới" mỗi request |
| Cold cache PostgreSQL (shared_buffers) | Lexical chạm heap lớn | Corpus ~vài trăm MB, đã được đọc nhiều lần | `pg_stat_statements` shared_blks_read |
| Planner/plan cache | Hàm plpgsql, plan đầu tiên đắt | Cùng loại plan cho 30 lần | Phân tích theo ordinal |
| PostgREST/pool (Supavisor) | Có thể | Không có số liệu | Log pool/PostgREST của dashboard |
| Lock/DDL do tiến trình khác | Không có session khác ở preflight | Không đo được tại 09:4x | `pg_stat_activity` lúc đó đã mất; log Postgres |
| Autovacuum/checkpoint | Có thể gây dừng ngắn | Không có dữ liệu | Log Postgres lúc đó |

**Root cause: CHƯA được chứng minh.** Chỉ chứng minh được: (a) lỗi nằm ở đuôi chứ không phải trung vị, (b) không có từ khóa bệnh lý, (c) phần lớn độ trễ trung vị là sàn ngoài DB.

## 4. Rủi ro nếu áp dụng 0018 (statement_timeout = 3 s)

- **Có thể suy ra từ HTTP client?** Chỉ **một chiều**: thời gian client ≥ thời gian thực thi trong DB (ĐÃ XÁC MINH về mặt logic). Vì mọi request < 3.000 ms ở client nên thời gian trong DB < 3 s: **không request nào trong 90 sẽ bị 0018 cắt**. Không suy ra được ngược lại: không biết thời gian DB thật (có thể 5 ms hoặc 2,9 s), không phải phân phối `statement_timeout`, và HTTP client **không** đo được độ đủ của 3 s. `statement_timeout` chỉ tính từ lúc PostgreSQL nhận câu lệnh, không tính mạng/gateway.
- **Biên:** max dense 2.943 → còn 57 ms so với 3.000 ở góc nhìn client; lexical 2.869 → 131 ms. Nếu sàn ngoài DB ≈ 250 ms (SUY LUẬN) thì thời gian DB tối đa ≈ 2,6–2,7 s, biên khoảng 0,3 s. **Mỏng.**
- **Cái giá thực tế:** hiện tại client sản xuất có read timeout 5 s (`LegalRagDatabaseSettings`). Một sự kiện chậm 3–5 s *hiện đang thành công*; sau 0018 sẽ bị hủy (SQLSTATE 57014) → repository retry (tối đa 2 lần) → nếu vẫn lỗi thì `DATABASE_RETRY_EXHAUSTED` → H2 hạ cấp `needs_attention`. Lợi ích của 0018 (giải phóng DB trong khoảng 5–8 s) nhỏ hơn rủi ro mới này nếu đuôi nằm trong 3–5 s.
- **Ước lượng minh họa (giả định, không phải đo):** 3/90 request > 1,5 s; nếu một nửa đuôi vượt 3 s thì ≈ 1–2% lệnh gọi bị cắt. Một job có thể thực hiện tới 300 lần đọc (ngân sách 100/100/100) → kỳ vọng vài lần bị cắt mỗi job; retry giảm nhiều **nếu** spike là ngẫu nhiên độc lập, không giảm nếu nguyên nhân kéo dài (CPU throttle). Chưa biết là loại nào.
- **Nếu spike nằm ngoài DB** (mạng/gateway): 0018 không ảnh hưởng chúng, nhưng cũng không có lợi gì cho chúng.
- Mức rủi ro hiện tại: **TRUNG BÌNH–CAO cho tính sẵn sàng (không có rủi ro mất dữ liệu)**: 0018 chỉ đổi cấu hình hàm và rollback đã diễn tập local, nhưng làm đuôi độ trễ thành lỗi.

## 5. Tính đại diện của đầu vào

| Thành phần | Nhận xét |
|---|---|
| Vector ngẫu nhiên đơn vị (seed cố định) | Chi phí quét exact không phụ thuộc giá trị vector (cùng 768 chiều, 5.548 dòng) → **đủ đại diện cho exact scan**; không đại diện cho phân bố điểm/ghép hạng, và `approximate=false` không dùng HNSW nên không bị ảnh hưởng |
| 10 từ khóa chung chung | Chạm trần 40 dòng (median 40, min 16), nhiều khớp → **thiên về nặng**; truy vấn thực nhiều từ (AND) khớp ít hơn → có thể nhanh hơn, hoặc cụm hiếm có thể khác. Mỗi từ khóa lặp 3 lần nên 1 từ khóa chậm cho ≥ 3 spike; thực tế chỉ có ≥ 2 |
| Số điều 1–30 | rows_min = 33: gần như luôn có kết quả; truy vấn thật nhắm một điều cụ thể có thể trả ít dòng (nhanh hơn). Không dùng làm bằng chứng về lookup rỗng |
| Một phiên, một thời điểm, một vị trí client, tuần tự | Không phản ánh vị trí backend thật (sàn mạng khác), tải đồng thời của worker, hay giờ cao điểm. Độ trễ của client dev ≠ backend triển khai |
| n = 30 | Không đủ để ước lượng p95; chênh lệch một mẫu đổi PASS ↔ STOP |

→ **Kết quả đo là synthetic và chỉ có giá trị chẩn đoán xu hướng, không phải đại diện cho lưu lượng thật.** Điều này **không** cho phép bỏ qua STOP.

## 6. So sánh với local rehearsal

Local (khôi phục từ backup, dữ liệu trùng full-hash): p95 ≤ 256 ms mọi RPC, max ≤ 257 ms, không có spike. Cloud: trung vị cao hơn ≈ 250 ms (sàn mạng) và **có spike ~2,9 s ở 2/3 RPC**. Local không có mạng thật, không có throttle gói Free, không có gateway, nên không dự đoán được đuôi Cloud. Local vẫn đúng với cơ chế 0018 (3,0 s hủy), nhưng **không chứng minh 3 s phù hợp với độ trễ Cloud**.

## 7. Kết luận

- **Root cause:** chưa được chứng minh. Đã chứng minh: đuôi 2/90 ≥ 2,8 s; không có lỗi; sàn mạng ≈ 250 ms (suy luận); không có từ khóa bệnh lý.
- **Rủi ro khi triển khai 0018:** trung bình–cao về sẵn sàng; thấp về toàn vẹn dữ liệu.
- **Gate:** STOP đúng theo quy tắc đã thống nhất (lexical p95 1.521 > 1.500); không nới ngưỡng, không sửa 0018.
- **GO/NO-GO hiện tại:** **NO-GO** cho triển khai 0018 lên Cloud. Chuyển trạng thái "CONDITIONAL GO" ở báo cáo preflight thành "NO-GO pending investigation".

## 8. Kế hoạch kiểm chứng bổ sung (read-only, cần owner duyệt từng bước; chưa thực hiện)

**Bước 0 — không đụng Cloud:** nâng cấp `h5b1a_cloud_http_gate.py`: ghi *từng request* (thứ tự, RPC, từ khóa/điều/seed, ms, thời điểm, cờ kết nối mới và thời gian TCP/TLS qua httpx trace, một số header phản hồi không nhạy như thời gian upstream nếu có); chạy xen kẽ ba RPC; không đổi ngưỡng; thêm cờ dừng.

**Bước 1 — bằng chứng sẵn có, không tạo tải mới (owner làm trên dashboard):**
- Logs/Reports quanh 09:4x giờ máy ngày 2026-11-06: Edge/API logs (thời gian phản hồi mỗi request), Postgres logs, CPU và Disk IO của Free plan (burst).
- Kết quả cho biết spike nằm *trong* hay *ngoài* DB.

**Bước 2 — đọc số liệu phía server qua MCP read-only (cần duyệt, một truy vấn):** `pg_stat_statements` cho 3 RPC (calls, mean/max/stddev exec time, shared_blks_read) nếu role đọc được. Cho thời gian DB thật của đúng 90 request vừa rồi (cộng các lệnh gọi trước đó, phải ghi chú). Nếu `max_exec_time` ≪ 2,9 s thì spike nằm ngoài DB và 0018 không bị ảnh hưởng; nếu ≈ 2,9 s thì spike là trong DB và 3 s không an toàn.

**Bước 3 — đo HTTP lại (cần duyệt, key service_role nhập qua prompt ẩn như lần trước):**
- 2 phiên cách nhau ≥ 15 phút và một phiên ở giờ khác; mỗi phiên 50 request/RPC xen kẽ, tuần tự, nghỉ 0,5 s giữa request (tổng ≤ 300/phiên), timeout 5 s mỗi request.
- Đầu vào: thêm tập đại diện hơn (từ khóa nhiều từ trích từ truy vấn mẫu của ContractWorker, vector lưu sẵn *chỉ tính trong phía script*, điều cụ thể) bên cạnh tập synthetic, ghi nhãn tách bạch.
- Điều kiện dừng: bất kỳ non-200/timeout; 2 request liên tiếp > 3 s; tổng > 300; hoặc phát hiện thay đổi dữ liệu (không có ghi nào).
- Quyết định: p95 đánh giá trên ≥ 100 mẫu/RPC gộp (cách tính giữ nguyên nearest-rank) và **báo cáo cả tỉ lệ request > 2,5 s và > 3 s** vì đó là điều 0018 quan tâm. Nếu tỉ lệ > 3 s khác 0, cần quyết định riêng của owner về giá trị timeout (không nằm trong phase này; sửa 0018 cần phase riêng).

**Bước 4 (tùy chọn, backend triển khai):** đo từ đúng môi trường sẽ gọi Cloud (nếu có), vì sàn mạng khác client hiện tại.

**Quyền cần:** Bước 0 không; Bước 1 quyền xem dashboard của owner; Bước 2 MCP read-only hiện có; Bước 3 key service_role nhập tương tác. Không cần quyền ghi ở bất kỳ bước nào.

## 9. Việc owner còn phải xác nhận
1. Chọn có thực hiện Bước 1 (dashboard) trước không (không tạo request mới, rẻ nhất).
2. Duyệt Bước 2 (một truy vấn `pg_stat_statements` read-only) nếu muốn.
3. Duyệt Bước 3 (đo lại) sau khi công cụ được nâng cấp.
4. Xác nhận backend triển khai thực tế nằm ở đâu (ảnh hưởng độ trễ mạng).
5. Không triển khai 0018 cho đến khi có phê duyệt riêng sau khi gate PASS.

## 10. Giới hạn của phân tích
Dựa trên một lần chạy và số tổng hợp; không có dữ liệu từng request nên không loại trừ được kết nối lạnh cho spike lexical; sàn mạng 250 ms là suy luận từ so sánh với local, không đo trực tiếp.
