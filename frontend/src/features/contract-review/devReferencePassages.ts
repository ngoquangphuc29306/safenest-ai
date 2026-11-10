// DEVELOPMENT FIXTURE ONLY. Passages are the offline backend output for a synthetic contract (docs/api/examples/
// review-v1.1.reference-passages.synthetic.json): verbatim public law text, source links from the Legal RAG metadata.
// They are reference material only (`applicability: not_verified`). Loaded through the DEV-guarded dynamic import.
import type { ReferencePassage } from './types'

export const devReferencePassages: ReferencePassage[] = [
  {
    "passage_id": "ref-1",
    "finding_id": "finding-2",
    "contract_article_number": 2,
    "document_number": "27/2023/QH15",
    "document_title": "Luật Nhà ở",
    "document_type": "Luật",
    "article_number": "172",
    "clause_number": "1",
    "point_label": null,
    "article_heading": "Điều 172. Đơn phương chấm dứt thực hiện hợp đồng thuê nhà ở",
    "excerpt": "1. Trong thời hạn thuê nhà ở theo thỏa thuận trong hợp đồng, bên cho thuê không được đơn phương chấm dứt thực hiện hợp đồng thuê nhà ở và thu hồi nhà ở đang cho thuê, trừ trường hợp quy định tại khoản 2 Điều này.",
    "excerpt_truncated": false,
    "source_url": "https://thuvienphapluat.vn/van-ban/Bat-dong-san/Luat-Nha-o-27-2023-QH15-528669.aspx",
    "effective_from": "2024-08-01",
    "corpus_version": "dev-legal-rag-local",
    "source_check": "source_snapshot_checked",
    "applicability": "not_verified",
    "structure_review_pending": false
  },
  {
    "passage_id": "ref-2",
    "finding_id": "finding-2",
    "contract_article_number": 2,
    "document_number": "27/2023/QH15",
    "document_title": "Luật Nhà ở",
    "document_type": "Luật",
    "article_number": "172",
    "clause_number": "2",
    "point_label": null,
    "article_heading": "Điều 172. Đơn phương chấm dứt thực hiện hợp đồng thuê nhà ở",
    "excerpt": "2. Bên cho thuê nhà ở có quyền đơn phương chấm dứt thực hiện hợp đồng thuê nhà ở và thu hồi nhà ở đang cho thuê khi thuộc một trong các trường hợp sau đây:\na) Bên cho thuê nhà ở thuộc tài sản công, nhà ở xã hội, nhà ở cho lực lượng vũ trang nhân dân, nhà lưu trú công nhân trong khu công nghiệp cho thuê không đúng thẩm quyền hoặc không đúng đối tượng hoặc không đủ điều kiện theo quy định của pháp luật về nhà ở;\nb) Bên thuê không trả đủ tiền thuê nhà ở theo thỏa thuận trong hợp đồng từ 03 tháng trở lên mà không có lý do đã được thỏa thuận trong hợp đồng;\nc) Bên thuê sử dụng nhà ở không đúng mục đích đã thỏa thuận trong hợp đồng;\nd) Bên thuê tự ý đục phá, cơi nới, cải tạo, phá dỡ nhà ở đang thuê;\nđ) Bên thuê chuyển đổi, cho mượn, cho thuê lại nhà ở đang thuê mà không có sự đồng ý của bên cho thuê;\ne) Bên thuê làm mất trật tự, vệ sinh môi trường, ảnh hưởng nghiêm trọng đến sinh hoạt của những người xung quanh đã được bên cho thuê nhà ở hoặc tổ trưởng tổ dân phố, trưởng thôn, làng, ấp, bản, buôn, phum, sóc lập biên bản đến lần thứ ba mà vẫn không khắc phục;\ng) Trường hợp quy định tại khoản 2 Điều 170 của Luật này.",
    "excerpt_truncated": false,
    "source_url": "https://thuvienphapluat.vn/van-ban/Bat-dong-san/Luat-Nha-o-27-2023-QH15-528669.aspx",
    "effective_from": "2024-08-01",
    "corpus_version": "dev-legal-rag-local",
    "source_check": "source_snapshot_checked",
    "applicability": "not_verified",
    "structure_review_pending": false
  },
  {
    "passage_id": "ref-3",
    "finding_id": null,
    "contract_article_number": 4,
    "document_number": "91/2015/QH13",
    "document_title": "Bộ luật Dân sự",
    "document_type": "Bộ luật",
    "article_number": "328",
    "clause_number": null,
    "point_label": null,
    "article_heading": "Điều 328. Đặt cọc",
    "excerpt": "1. Đặt cọc là việc một bên (sau đây gọi là bên đặt cọc) giao cho bên kia (sau đây gọi là bên nhận đặt cọc) một khoản tiền hoặc kim khí quý, đá quý hoặc vật có giá trị khác (sau đây gọi chung là tài sản đặt cọc) trong một thời hạn để bảo đảm giao kết hoặc thực hiện hợp đồng.\n2. Trường hợp hợp đồng được giao kết, thực hiện thì tài sản đặt cọc được trả lại cho bên đặt cọc hoặc được trừ để thực hiện nghĩa vụ trả tiền; nếu bên đặt cọc từ chối việc giao kết, thực hiện hợp đồng thì tài sản đặt cọc thuộc về bên nhận đặt cọc; nếu bên nhận đặt cọc từ chối việc giao kết, thực hiện hợp đồng thì phải trả cho bên đặt cọc tài sản đặt cọc và một khoản tiền tương đương giá trị tài sản đặt cọc, trừ trường hợp có thỏa thuận khác.",
    "excerpt_truncated": false,
    "source_url": "https://thuvienphapluat.vn/van-ban/Quyen-dan-su/Bo-luat-dan-su-2015-296215.aspx",
    "effective_from": "2017-01-01",
    "corpus_version": "dev-legal-rag-local",
    "source_check": "source_snapshot_checked",
    "applicability": "not_verified",
    "structure_review_pending": false
  }
]
