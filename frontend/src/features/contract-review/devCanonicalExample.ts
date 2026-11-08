// DEVELOPMENT FIXTURE ONLY. Exact copy of docs/api/examples/review-v1.1.synthetic.json (synthetic Case B contract,
// no private data). Typed as the backend DTO so a schema drift fails the TypeScript build. Never import this module
// statically from production code: it is loaded through a DEV-guarded dynamic import.
import type { ReviewResponse } from './types'

export const canonicalV11Example: ReviewResponse = {
  review_id: '00000000-0000-4000-8000-0000000000a1',
  contract_id: '00000000-0000-4000-8000-0000000000c1',
  status: 'needs_attention',
  error_code: null,
  created_at: '2026-11-07T00:00:00Z',
  started_at: '2026-11-07T00:00:05Z',
  completed_at: '2026-11-07T00:01:30Z',
  report: {
    schema_version: '1.1',
    corpus_version: 'dev-legal-rag-local',
    input_quality: 'degraded',
    document_summary: 'AI đã sàng lọc 5 điều khoản của hợp đồng; 3 điều khoản có điểm nên kiểm tra trước khi ký.',
    findings: [
      {
        finding_id: 'finding-1',
        category: 'rent_and_fees',
        severity: 'informational',
        title: 'Điều khoản cần làm rõ: Thay đổi giá',
        contract_quote: {
          text: 'Điều 3. Tăng giá\nBên A có quyền tăng giá thuê bất cứ lúc nào mà không cần báo trước cho Bên B.',
          page: 1,
          quote_status: 'uncertain'
        },
        explanation: 'Điều khoản có 1 điểm nên kiểm tra trước khi ký: Thay đổi giá. Thay đổi giá: Cần làm rõ việc điều chỉnh liên quan đến «Bên A có quyền tăng giá thuê bất cứ lúc nào mà không cần báo trước cho Bên B.». Nếu mức và thời điểm điều chỉnh không rõ, chi phí thuê có thể tăng ngoài dự tính. Điểm này do AI chọn từ nguyên văn; chưa được người kiểm tra.',
        legal_references: [],
        recommended_questions: [
          'Có giới hạn mức điều chỉnh không; nếu có, là bao nhiêu?',
          'Việc điều chỉnh có được báo trước không, và trước bao lâu?'
        ],
        recommended_actions: [
          'Cần làm rõ việc điều chỉnh liên quan đến «Bên A có quyền tăng giá thuê bất cứ lúc nào mà không cần báo trước cho Bên B.».'
        ],
        limitations: [
          'Mức lưu ý của AI: nên hỏi rõ nội dung này trước khi ký.',
          'Không có tài liệu pháp luật tham khảo nào được đưa vào báo cáo; nhận xét chỉ dựa trên nội dung hợp đồng.',
          'Cờ kiểm tra của AI: AI_RISK_SELECTION_UNVERIFIED.',
          'Chưa xác minh được căn cứ pháp luật tương ứng trong corpus đã chọn.'
        ]
      },
      {
        finding_id: 'finding-2',
        category: 'other',
        severity: 'informational',
        title: 'Điều khoản cần làm rõ: Chấm dứt hợp đồng; Phạt, bồi thường',
        contract_quote: {
          text: 'Điều 4. Chấm dứt\nBên A được đơn phương chấm dứt hợp đồng và lấy lại phòng bất cứ lúc nào, không cần báo trước và không bồi thường. Bên B tự ý rời đi phải trả phạt bằng sáu tháng tiền thuê.',
          page: 1,
          quote_status: 'uncertain'
        },
        explanation: 'Điều khoản có 2 điểm nên kiểm tra trước khi ký: Chấm dứt hợp đồng; Phạt, bồi thường. Chấm dứt hợp đồng: Cần làm rõ trường hợp chấm dứt liên quan đến «Bên A được đơn phương chấm dứt hợp đồng và lấy lại phòng bất cứ lúc nào, không cần báo trước và không bồi thường.». Nếu điều kiện chấm dứt không rõ, việc trả phòng sớm hoặc bị yêu cầu trả phòng dễ gây thiệt hại. Điểm này do AI chọn từ nguyên văn; chưa được người kiểm tra. Phạt, bồi thường: Cần làm rõ mức và căn cứ của «Bên B tự ý rời đi phải trả phạt bằng sáu tháng tiền thuê.». Nếu mức phạt hoặc cách tính thiệt hại không rõ, khoản phải trả có thể lớn hơn dự tính. Điểm này do AI chọn từ nguyên văn; chưa được người kiểm tra.',
        legal_references: [],
        recommended_questions: [
          'Theo câu này, bên nào được chấm dứt hợp đồng, và có cần báo trước không?',
          'Khoản liên quan đến «Bên B tự ý rời đi phải trả phạt bằng sáu tháng tiền thuê.» được tính theo căn cứ nào?',
          'Nếu có tiền cọc hoặc tiền thuê trả trước, khi chấm dứt theo câu này chúng được xử lý thế nào?',
          'Có mức tối đa cho khoản này không?'
        ],
        recommended_actions: [
          'Cần làm rõ trường hợp chấm dứt liên quan đến «Bên A được đơn phương chấm dứt hợp đồng và lấy lại phòng bất cứ lúc nào, không cần báo trước và không bồi thường.».',
          'Cần làm rõ mức và căn cứ của «Bên B tự ý rời đi phải trả phạt bằng sáu tháng tiền thuê.».'
        ],
        limitations: [
          'Mức lưu ý của AI: nên hỏi rõ nội dung này trước khi ký.',
          'Không có tài liệu pháp luật tham khảo nào được đưa vào báo cáo; nhận xét chỉ dựa trên nội dung hợp đồng.',
          'Cờ kiểm tra của AI: AI_RISK_SELECTION_UNVERIFIED, QUERY_SOURCE_TOPIC_UNRESOLVED.',
          'Chưa xác minh được căn cứ pháp luật tương ứng trong corpus đã chọn.'
        ]
      },
      {
        finding_id: 'finding-3',
        category: 'other',
        severity: 'informational',
        title: 'Điều khoản cần làm rõ: Vào phòng, riêng tư',
        contract_quote: {
          text: 'Điều 5. Ra vào phòng\nBên A được tự do vào phòng của Bên B vào mọi thời điểm, kể cả khi Bên B không có mặt.',
          page: 1,
          quote_status: 'verified'
        },
        explanation: 'Điều khoản có 1 điểm nên kiểm tra trước khi ký: Vào phòng, riêng tư. Vào phòng, riêng tư: Cần làm rõ «Bên A được tự do vào phòng của Bên B vào mọi thời điểm, kể cả khi Bên B không có mặt.» liên quan thế nào đến việc vào phòng. Nếu điều kiện vào phòng không rõ, quyền sử dụng phòng riêng của bạn có thể bị ảnh hưởng. Điểm này do AI chọn từ nguyên văn; chưa được người kiểm tra.',
        legal_references: [],
        recommended_questions: [
          'Việc vào phòng có cần báo trước và có cần bạn có mặt không?',
          'Có trường hợp ngoại lệ nào không; nếu có, gồm những trường hợp gì?'
        ],
        recommended_actions: [
          'Cần làm rõ «Bên A được tự do vào phòng của Bên B vào mọi thời điểm, kể cả khi Bên B không có mặt.» liên quan thế nào đến việc vào phòng.'
        ],
        limitations: [
          'Mức lưu ý của AI: nên hỏi rõ nội dung này trước khi ký.',
          'Không có tài liệu pháp luật tham khảo nào được đưa vào báo cáo; nhận xét chỉ dựa trên nội dung hợp đồng.',
          'Cờ kiểm tra của AI: AI_RISK_SELECTION_UNVERIFIED, QUERY_SOURCE_TOPIC_UNRESOLVED.',
          'Chưa xác minh được căn cứ pháp luật tương ứng trong corpus đã chọn.'
        ]
      }
    ],
    overall_assessment: {
      summary: 'Kết quả sàng lọc của AI cần được người xem xét. 3 trong 5 điều khoản có điểm nên kiểm tra trước khi ký. Đây chỉ là gợi ý để hỏi lại trước khi ký và không thay thế ý kiến của người có chuyên môn.',
      overall_risk_level: 'undetermined',
      limitations: [
        'Mức lưu ý chỉ cho biết nội dung nên được hỏi lại trước khi ký.',
        'Báo cáo này không trích dẫn văn bản pháp luật; mọi tài liệu pháp luật do AI tìm được đều chưa xác minh.',
        'Báo cáo này không đánh giá mức rủi ro tổng thể của hợp đồng.',
        '2 điều khoản không nêu được điểm cần chú ý theo danh mục hiện có; bạn vẫn nên đọc kỹ nguyên văn.',
        '1 điều khoản chưa được sàng lọc đầy đủ; chưa có kết luận về các điều khoản này.',
        'Cờ kiểm tra của AI: AI_RISK_ITEM_REJECTED, AI_RISK_SELECTION_UNVERIFIED, ISSUE_ANCHOR_ONLY_IN_TITLE, ISSUE_SUGGESTION_NOT_SOURCE_MATCHED, QUERY_ISSUE_BINDING_UNRESOLVED, QUERY_SOURCE_TOPIC_UNRESOLVED.',
        'Một số nội dung giải thích do AI soạn không được đưa vào báo cáo; báo cáo cần được người xem xét kỹ.',
        'Chưa xác minh được căn cứ pháp luật tương ứng trong corpus đã chọn.',
        'Phạm vi sàng lọc: báo cáo chỉ xét các điều khoản hệ thống tách được từ văn bản OCR và không bảo đảm OCR đã đọc đủ toàn bộ hợp đồng. Sàng lọc không phải là xác minh pháp lý.',
        'Đã tách 5 điều khoản: 3 có điểm nên hỏi lại, 1 có gợi ý của AI bị loại vì không đạt kiểm tra tự động, 1 chưa ghi nhận điểm cần chú ý, 0 chưa được sàng lọc.'
      ]
    },
    disclaimer: 'Thông tin chỉ mang tính chất tham khảo, không phải tư vấn pháp lý chính thức.',
    coverage: {
      ledger_version: '1',
      scope: 'extracted_clauses',
      legal_verification: 'not_performed',
      extraction: {
        pages: 1,
        clauses_extracted: 5,
        structure: 'article_headings',
        uncertain_spans: 0,
        numbering_gap_count: 0,
        numbering_gaps: [],
        preamble: {
          classification: 'title_only',
          pages: 1,
          end_page_offset: 39,
          analysed: false
        }
      },
      summary: {
        risk_accepted: 3,
        risk_rejected: 1,
        no_risk_selected: 1,
        not_screened: 0,
        incomplete_clauses: 1,
        ocr_uncertain_clauses: 0
      },
      items: [
        {
          clause_id: '9c68b52bdaee9c4124ea14bb40a3ac2f1316f8fb47e89a7c363e1672b3a38445',
          article_number: 1,
          segments: [
            {
              page: 1,
              page_start: 39,
              page_end: 97,
              block_index: 1,
              block_start: 0,
              block_end: 58
            }
          ],
          outcome: 'no_risk_selected',
          completion: 'complete',
          incomplete_reasons: [],
          source: 'clear',
          quote: null,
          quote_scope: 'none',
          finding_id: null
        },
        {
          clause_id: '3e0dca0cafb359505ae176b0de518846b2a45ea95adef2726407e347f6ad4d5c',
          article_number: 2,
          segments: [
            {
              page: 1,
              page_start: 98,
              page_end: 241,
              block_index: 2,
              block_start: 0,
              block_end: 143
            }
          ],
          outcome: 'risk_rejected',
          completion: 'incomplete',
          incomplete_reasons: [
            'items_rejected'
          ],
          source: 'clear',
          quote: {
            text: 'Điều 2. Tiền đặt cọc\nBên B đặt cọc 12.000.000 đồng, tương đương bốn tháng tiền thuê. Bên A không hoàn lại tiền cọc trong bất kỳ trường hợp nào.',
            page: 1,
            quote_status: 'verified'
          },
          quote_scope: 'clause',
          finding_id: null
        },
        {
          clause_id: 'd6b2cf59a6bffaf6785c8d5ad7692affce2f4c5d1092dc9f62963040268f7ef9',
          article_number: 3,
          segments: [
            {
              page: 1,
              page_start: 242,
              page_end: 336,
              block_index: 3,
              block_start: 0,
              block_end: 94
            }
          ],
          outcome: 'risk_accepted',
          completion: 'complete',
          incomplete_reasons: [],
          source: 'clear',
          quote: null,
          quote_scope: 'none',
          finding_id: 'finding-1'
        },
        {
          clause_id: '2bca949e1ce1c2dbaae8c2d0b7b1c3fbaf09eeed3d49992384bdf43d695f8d5b',
          article_number: 4,
          segments: [
            {
              page: 1,
              page_start: 337,
              page_end: 525,
              block_index: 4,
              block_start: 0,
              block_end: 188
            }
          ],
          outcome: 'risk_accepted',
          completion: 'complete',
          incomplete_reasons: [],
          source: 'clear',
          quote: null,
          quote_scope: 'none',
          finding_id: 'finding-2'
        },
        {
          clause_id: 'd824bec309fdbab1d54d1d684b745c40358268ea61b33018ef6e3b168fe032c2',
          article_number: 5,
          segments: [
            {
              page: 1,
              page_start: 526,
              page_end: 632,
              block_index: 5,
              block_start: 0,
              block_end: 106
            }
          ],
          outcome: 'risk_accepted',
          completion: 'complete',
          incomplete_reasons: [],
          source: 'clear',
          quote: null,
          quote_scope: 'none',
          finding_id: 'finding-3'
        }
      ]
    }
  }
}
