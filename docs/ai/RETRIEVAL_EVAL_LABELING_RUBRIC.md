# Rubric gán nhãn Retrieval Evaluation (DRAFT, UNREVIEWED)

**Trạng thái: toàn bộ nhãn là `UNREVIEWED`, do AI đề xuất làm điểm xuất phát, kể cả Điều 328 BLDS 2015.** Không có reviewer nào đã duyệt (`reviewer_approved = false` ở mọi dòng). Bộ này **không phải held-out**, **không dùng cho G5b**, và không được dùng để tinh chỉnh rồi báo như kết quả độc lập.

Dữ liệu: `docs/ai/RETRIEVAL_EVAL_QUERIES_UNREVIEWED.jsonl` (30 truy vấn, 6 mỗi nhóm). Mô tả bối cảnh: mục 7n và 7o của `PHASE_3_HYBRID_LITE_EVALUATION.md`.

## 1. Năm nhóm
1. Đặt cọc vs ký cược. 2. Thuê nhà vs thuê mua nhà. 3. Hoàn tiền cọc vs trả tiền thuê. 4. Bồi thường hư hỏng do bên thuê gây ra. 5. Điều kiện và ngoại lệ.

## 2. Mỗi dòng JSONL
| Trường | Ý nghĩa |
|---|---|
| `query_id`, `group`, `intent` | định danh, nhóm, ý định |
| `variants.short` / `.natural` | biến thể từ khóa ngắn và câu tự nhiên (AI viết) |
| `variants.gemini_saved` | query Gemini đã sinh và được lưu trong artifact Tier 2 (chỉ có ở nhóm 3, 4); `null` nếu không có. Không sinh thêm bằng API |
| `gold[]` | điều khoản kỳ vọng liên quan: `chunk_id` đầy đủ lấy từ manifest đã duyệt, `chunk_relevance` 0/1/2, `unit_labels[]` (khoản/điểm, 0/1/2), `rationale` |
| `hard_negatives[]` | chunk dễ nhầm (ví dụ ký cược thay vì đặt cọc, thuê mua thay vì thuê), kèm lý do |
| `notes` | `transaction_type`, `legal_applicability`, `effective_date` |
| `label_status`, `labeled_by`, `reviewer_approved`, `reviewers`, `adjudication` | trạng thái duyệt; mặc định UNREVIEWED / false / rỗng |
| `held_out`, `use_for_g5b` | luôn `false` |

## 3. Thang relevance (áp dụng cho chunk **và** cho khoản/điểm)
- **2 — trực tiếp:** quy định trả lời đúng câu hỏi pháp lý của truy vấn, đúng loại giao dịch (thuê vs thuê mua, đặt cọc vs ký cược).
- **1 — hỗ trợ:** cần để hiểu hoặc áp dụng (định nghĩa, nguyên tắc chung, điều khoản đối chiếu) nhưng không tự trả lời.
- **0 — không liên quan hoặc gây nhầm:** gồm cả điều khoản cùng chủ đề nhưng khác loại giao dịch. Các hard negative mặc định 0.

Mức chunk và mức khoản/điểm có thể khác nhau (một chunk cả Điều có thể 2 nhưng chỉ một khoản là 2). Nhãn mức khoản/điểm dùng để đo **context precision** của hai excerpt gửi Gemini.

## 4. Quy tắc cho reviewer
1. Ít nhất 2 người có chuyên môn pháp lý Việt Nam gán nhãn độc lập; bất đồng được giải quyết và ghi vào `adjudication`. Chỉ khi đó mới đặt `reviewer_approved = true`, kèm `reviewers`.
2. **Hiệu lực:** xác nhận ngày hiệu lực, văn bản sửa đổi/thay thế (corpus có cả luật sửa đổi) và điều khoản có hiệu lực tại thời điểm của hợp đồng. Trường `effective_date` mặc định `UNVERIFIED` — không dựa vào nó.
3. **Phạm vi áp dụng:** đặc biệt Luật Kinh doanh bất động sản 29/2023/QH15 (Điều 18, 19, 21, 23, 25) với cá nhân cho thuê phòng trọ không có tính chất kinh doanh; Luật Nhà ở 27/2023/QH15 với nhà ở thương mại / xã hội / công vụ. Nếu không áp dụng, hạ về 0 và ghi lý do.
4. **Loại giao dịch:** thuê ≠ thuê mua; đặt cọc (bảo đảm giao kết/thực hiện hợp đồng) ≠ ký cược (chỉ khi thuê tài sản là động sản) ≠ ký quỹ.
5. Có thể thêm chunk gold/negative mà AI bỏ sót; không xóa hard negative nếu chưa ghi lý do.
6. Không dùng bộ này để tinh chỉnh query/ranking rồi báo như held-out; bộ held-out phải tách riêng.

## 5. Chỉ số (định nghĩa; chưa báo điểm vì chưa có nhãn đã duyệt)
Recall@{5,10,40} theo gold có relevance ≥ 1; MRR theo gold relevance = 2; nDCG@K với gain = relevance; context precision = tỉ lệ trong hai excerpt gửi Gemini là relevance ≥ 1 ở mức khoản/điểm **và** đúng loại giao dịch; answer grounding do người chấm.

## 6. Giới hạn
Nhãn là đề xuất của AI dựa trên văn bản corpus; có thể sai hoặc thiếu. Câu "BLDS không nêu thời hạn hoàn cọc" (RQ-303) là giả thuyết cần xác nhận. Không có số liệu nào được rút ra từ bộ này cho đến khi có duyệt.
