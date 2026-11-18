# GAP-01 — Xóa hợp đồng và báo cáo AI (design)

> Trạng thái: **Đề xuất, chờ owner duyệt** (rà soát lần 2, 2026-11-18). Bằng chứng: [audit §1.1](2026-11-18-high-priority-gaps-audit.md#11-gap-01--chi-tiết-đã-xác-minh).
> Quyết định đã duyệt áp dụng: D-04 (một endpoint xóa, 202, không hủy được), D-10 (xóa cả dữ liệu phái sinh), D-06.

## 1. Vấn đề và tác động
Người dùng thật đã tải lên hợp đồng (họ tên, CCCD, địa chỉ, số tiền) nhưng **không có cách nào xóa** trong ứng dụng. Nút "Yêu cầu xóa" chỉ có ở bản xem trước dev. Backend đã có đường xóa đầy đủ, có kiểm thử, nhưng frontend không gọi.

## 2. Hai mốc phải tách bạch
| Mốc | Ý nghĩa (đã xác minh trong SQL) | Người dùng thấy | Ai theo dõi |
|---|---|---|---|
| **Đã nhận yêu cầu** (HTTP 202) | Đọc bị chặn ngay; review bị hủy; không tạo review mới; yêu cầu được ghi | Thẻ biến mất + câu "Đã nhận yêu cầu xóa…" | UI |
| **Đã xóa vật lý** (`deletion_request.status = completed`) | Object Storage (file gốc + văn bản OCR) và các hàng DB đã xóa; chỉ còn tombstone/audit/idempotency hash | Không hiển thị trong MVP | Vận hành (§9) |
UI **không bao giờ** nói "đã xóa xong" / "đã xóa vĩnh viễn" như một sự việc đã xảy ra. Câu xác nhận nói về hậu quả ("sẽ bị xóa", "không thể khôi phục"), câu sau 202 nói về trạng thái thật ("đã nhận yêu cầu", "đang được xóa").

## 3. Yêu cầu
**Chức năng**
- F1. Trên mỗi thẻ hợp đồng trong Lịch sử (người dùng đã đăng nhập, mọi build), có hành động "Xóa hợp đồng".
- F2. Xác nhận trước khi gửi: hợp đồng **và mọi báo cáo** sẽ bị xóa, không hoàn tác được, phân tích đang chạy sẽ dừng.
- F3. 202 → bỏ thẻ, hiện thông báo trạng thái (mục 6).
- F4. 404 (`RESOURCE_NOT_ACCESSIBLE`) → hợp đồng đã không còn truy cập được → bỏ thẻ như F3 nhưng không báo lỗi; tải lại trang đầu.
- F5. Lỗi khác (mạng, 401, 429, 5xx, 503 `FEATURE_NOT_ENABLED`, `invalid_response`) → giữ thẻ, lỗi an toàn trong thẻ, thử lại được.
- F6. Một thẻ chỉ có tối đa một request xóa đang bay; backend vốn idempotent.
- F7. Xóa không làm hỏng phân trang: "Tải thêm" sau khi xóa không bỏ sót và không lặp hợp đồng.

**Phi chức năng**: không log/hiện tên file hay id trong lỗi; vùng bấm ≥ 44 px; thao tác bằng bàn phím; `role="status"` / `role="alert"`; không thêm dependency, component dialog hay state toàn cục.

## 4. Phạm vi
- **MVP**: nút trên thẻ Lịch sử, `window.confirm`, `DELETE`, cập nhật danh sách đúng phân trang, bổ sung runbook giám sát chỉ-đọc.
- **Non-goals**: hiển thị tiến trình xóa vật lý (`GET /deletion-requests/{id}`); xóa từ màn báo cáo; xóa hàng loạt; xóa riêng một báo cáo (không tồn tại như tài nguyên); hủy yêu cầu xóa (D-04); upload dở (`upload_status ≠ ready`, §8); đổi backend/migration; job TTL; cảnh báo tự động (alerting).

## 5. Kiến trúc hiện có tái sử dụng
- `createHistoryApi` (`frontend/src/lib/api/historyApi.ts:62-80`); client đã có `delete` (`lib/api/client.ts:264`).
- `useContractHistory` (`features/contracts/useContractHistory.ts`) — sở hữu `records`, `loaded` (offset).
- `SavedContractsScreen`/`SavedContractCard` (`SavedContractsScreen.tsx:43-110`) — có sẵn nút `Trash2`, prop `onRemove` (đang chỉ cho preview).
- `describeFailure` (`features/contract-review/useLiveReview.ts:22-38`).
- Backend nguyên trạng: `DELETE /api/v1/contracts/{id}` → `202 { deletion_request_id, status_url }`.
- Runbook `docs/backend/MVP_RECOVERY_RUNBOOK.md` §"Theo dõi chỉ đọc", §"Contract deletion và tombstone".

## 6. Luồng và UI

```mermaid
sequenceDiagram
    participant U as Người dùng
    participant C as SavedContractCard
    participant H as useContractHistory
    participant B as Backend
    participant W as Worker
    U->>C: "Xóa hợp đồng"
    C->>U: window.confirm
    U-->>C: OK
    C->>H: remove(id)
    H->>B: DELETE /api/v1/contracts/{id}
    B-->>H: 202 (đã nhận) — đọc bị chặn ngay
    H->>H: bỏ record, loaded -= 1, notice
    Note over B,W: Sau quiescence: W xóa Storage → finish_contract_deletion → completed | failed (≤ 3 lần)
```

| Trạng thái | Hiển thị |
|---|---|
| Bình thường | Nút phụ "Xóa hợp đồng" (`Trash2`) trong khu hành động của thẻ; có cả khi chưa có review |
| Đang gửi | Nút `aria-disabled`, nhãn "Đang gửi yêu cầu xóa…" |
| Sau 202/404 | Thẻ biến mất; một dòng `role="status"` trên danh sách: **"Đã nhận yêu cầu xóa. Hợp đồng và báo cáo không còn truy cập được; dữ liệu đang được xóa khỏi hệ thống."** |
| Lỗi | `role="alert"` trong thẻ: câu từ `describeFailure`; nút bấm lại được |

Câu xác nhận (đề xuất): *"Xóa “{tên file}”? Hợp đồng và mọi báo cáo phân tích sẽ bị xóa và không thể khôi phục. Nếu hợp đồng đang được phân tích, quá trình đó sẽ dừng."* (bỏ chữ "vĩnh viễn" của bản 1 để không ngầm hứa về backup/nhà cung cấp — đồng bộ GAP-02.)

## 7. Hợp đồng API và dữ liệu
Không đổi. Client: `deleteContract(contractId, signal?) → { deletionRequestId }`; kiểm UUID trước khi gọi; body thiếu/sai `deletion_request_id` → `invalid_response` (xử lý như F5: thẻ giữ lại vì không chắc server đã nhận — người dùng bấm lại an toàn vì idempotent).

## 8. Tình huống biên
| Tình huống | Hành vi | Căn cứ |
|---|---|---|
| Bấm hai lần nhanh | Request thứ hai không được gửi (guard theo id) | F6 |
| Hai tab cùng xóa / xóa lại sau khi đã hoàn tất | Backend trả **202 cùng id** (yêu cầu cũ được giữ) → như thành công | audit §1.1 |
| Xóa ở tab A, tab B còn thẻ cũ | Tab B bấm xóa → 202 cùng id hoặc 404 → bỏ thẻ; bấm "Xem kết quả" → 404 "Không tìm thấy báo cáo…" (có sẵn) | `useLiveReview.ts:28` |
| Review đang `queued/processing` | Backend hủy review; xóa vật lý chờ quiescence (≤ lease, `REVIEW_LEASE_SECONDS=1300`); UI không đổi | `0005…:376-382`, `0010…:124-126` |
| Đang "Tải thêm" khi xóa (và ngược lại) | **Loại trừ lẫn nhau** (cập nhật trước khi triển khai B1): khi `loadingMore` → mọi nút xóa `aria-disabled` và `remove()` trả về ngay không gửi request; khi có xóa đang bay → "Tải thêm" `aria-disabled` và `loadMore()` không chạy. Lý do: trang đang bay mang `offset` cũ và khi về sẽ đặt `loaded = offset + n`, xóa mất phần `-1`; nếu `DELETE` tới server trước truy vấn trang thì thêm một hợp đồng bị bỏ sót. Loại trừ nhau loại bỏ cả hai cuộc đua mà không cần bộ đếm. Lọc theo tập id đã xóa khi gộp trang vẫn giữ (phòng thủ). Tải lại trang đầu (`load(0)` sau 404, nút "Thử lại") hủy mọi trang đang bay như hiện nay. | F7 |
| Phân trang sau xóa | `loaded -= 1` cho mỗi xóa thành công (202/404) để offset tiếp theo không bỏ sót; khi gộp trang, bỏ id đã có (chống trùng do upload mới ở tab khác) | audit §1.1 |
| Token hết hạn (401) | "Phiên đăng nhập đã hết hạn…"; giữ thẻ | `useLiveReview.ts:27` |
| Cờ review tắt (503) | "Tính năng rà soát hợp đồng chưa được bật…"; giữ thẻ | `useLiveReview.ts:34` |
| Upload dở (`upload_status ≠ ready`) | Không hiện trong Lịch sử, API trả 404 → **ngoài phạm vi UI**; xử lý bằng `scripts/recover_pending_uploads.py` theo runbook §"Upload journal bị bỏ dở" | `0005…:370`; runbook |
| Xóa vật lý thất bại 3 lần (`deletion_failed`) | Người dùng không thấy (thẻ đã ẩn, đọc vẫn bị chặn). Vận hành phát hiện và xử lý theo §9 | `0010…:130-134` |

## 9. Giám sát vận hành tối thiểu (`deletion_failed`)
Không thêm code, alerting hay dịch vụ. Bổ sung vào `MVP_RECOVERY_RUNBOOK.md`, mục "Contract deletion và tombstone":
1. **Tín hiệu log**: worker ghi `contract_deletion_retry_required deletion_request_id=<uuid>` mỗi lần một lượt xóa thất bại (`workers/contracts.py:269`). Tìm chuỗi này trong log Render (thủ công).
2. **Truy vấn chỉ-đọc, chỉ đếm/ID** (không đọc tên file, path, nội dung), chạy bởi database owner theo lịch do owner chọn (đề xuất: sau mỗi đợt demo/kiểm thử thật và hằng tuần):
   - yêu cầu thất bại hết lượt: `status='failed' AND attempt_count>=3`;
   - yêu cầu kẹt: `status='processing' AND lease_expires_at < now() - interval '1 hour'`;
   - yêu cầu chưa được claim quá lâu: `status='accepted' AND created_at < now() - interval '1 day'`.
3. **Xử lý**: chỉ điều tra (nguyên nhân Storage/quyền/manifest). Mọi thao tác ghi (đặt lại `attempt_count`, xóa object thủ công) là **ghi dữ liệu production** → cần owner duyệt từng trường hợp, theo AGENTS.md mục Database/MCP. Không tự gỡ read-block, không đổi `completed`.
Đây là bổ sung tài liệu, không đổi hành vi hệ thống.

## 10. Phương án và quyết định
| Chủ đề | Phương án | Đề xuất |
|---|---|---|
| Hộp xác nhận | (a) `window.confirm` (repo dùng sẵn `ContractReviewFlow.tsx:267,307,317`); (b) dialog tự viết | **(a)** |
| Sau 202 | (a) bỏ thẻ ngay; (b) poll tới `completed` | **(a)**: đọc đã bị chặn (D-04); poll tới ~22 phút là UX tệ |
| Phân trang | (a) điều chỉnh offset + chống trùng; (b) reload trang đầu sau mỗi lần xóa | **(a)**: không mất vị trí cuộn, không thêm request; (b) chỉ khi 404 |
| Giám sát `deletion_failed` | (a) runbook + truy vấn chỉ-đọc; (b) endpoint/alert mới | **(a)** cho MVP |

## 11. Tiêu chí chấp nhận
1. Có nút "Xóa hợp đồng" trên mọi thẻ của người dùng đã đăng nhập ở production build (không phụ thuộc `DEV`).
2. Hủy hộp xác nhận → không request.
3. 202 → thẻ biến mất, câu trạng thái đúng mục 6; reload → không quay lại. **Không** câu nào khẳng định đã xóa vật lý.
4. 404 → thẻ biến mất, không lỗi đỏ.
5. 401/429/5xx/503/mạng/`invalid_response` → thẻ còn, lỗi an toàn, thử lại được.
6. Bấm liên tiếp → đúng 1 request.
7. Danh sách 25 hợp đồng (trang 20): xóa 1 ở trang 1 rồi "Tải thêm" → nhận đủ 5 hợp đồng còn lại, không thiếu, không trùng.
8. Preview dev (xóa cục bộ) giữ nguyên.
9. Runbook có §9 (log + 3 truy vấn + quy tắc ghi cần duyệt).
10. **Kiểm thử thật (owner cho phép riêng):** hợp đồng giả trên tài khoản thử nghiệm: 202 → `GET /contracts/{id}` 404 → sau worker, `GET /deletion-requests/{id}` = `completed`. Chưa chạy ⇒ `UNVERIFIED`.

## 12. Câu hỏi mở / cổng duyệt
- Q1 (owner): duyệt câu xác nhận và câu trạng thái.
- Q2 (owner): ai chạy truy vấn giám sát và theo lịch nào.
- Q3 (pháp lý, không chặn batch): `DATA_RETENTION.md` §9 checklist vẫn chưa tick.
