// MOCK_VERIFIED: pure presentation helpers over synthetic fixtures; no rendering, no backend. Task 7A (report clarity).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { canonicalV11Example } from '../../src/features/contract-review/devCanonicalExample.ts'
import {
  clauseLabel,
  coverageBadges,
  coverageDomId,
  coverageSummaryGroups,
  findingLinkLabel,
  userFacingLimitations,
} from '../../src/features/contract-review/reportPresentation.ts'
import type { CoverageEntry } from '../../src/features/contract-review/types.ts'

const RAW_CODE = /\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/

function allLimitations(): string[][] {
  const lists: string[][] = []
  const report = canonicalV11Example.report                               // the synthetic Case B report (docs/api/examples)
  if (!report) return lists
  lists.push(report.overall_assessment.limitations)
  for (const finding of report.findings) lists.push(finding.limitations)
  return lists
}

test('no raw diagnostic code is shown, while the report object itself still carries the codes', () => {
  const lists = allLimitations()
  assert.ok(lists.flat().some((line) => RAW_CODE.test(line)), 'fixture must contain codes, or this test proves nothing')
  const before = JSON.stringify(canonicalV11Example)
  for (const list of lists) for (const line of userFacingLimitations(list)) assert.doesNotMatch(line, RAW_CODE, line)
  assert.equal(JSON.stringify(canonicalV11Example), before)              // the DTO is never edited
})

test('a code-only sentence is removed, every other warning stays, in order', () => {
  const input = [
    'Mức lưu ý chỉ cho biết nội dung nên được hỏi lại trước khi ký.',
    'Cờ kiểm tra của AI: AI_RISK_SELECTION_UNVERIFIED, QUERY_SOURCE_TOPIC_UNRESOLVED.',
    'Chưa xác minh được căn cứ pháp luật tương ứng trong corpus đã chọn.',
  ]
  assert.deepEqual(userFacingLimitations(input), [input[0], input[2]])
})

test('a warning sharing a string with the codes keeps its own sentence', () => {
  assert.deepEqual(
    userFacingLimitations(['1 điều khoản chưa được sàng lọc đầy đủ. Cờ kiểm tra của AI: AI_RISK_ITEM_REJECTED, ISSUE_ANCHOR_ONLY_IN_TITLE.']),
    ['1 điều khoản chưa được sàng lọc đầy đủ.'],
  )
})

test('a readable reason inside the flag list (retrieval failure) is kept in plain words', () => {
  assert.deepEqual(
    userFacingLimitations(['Cờ kiểm tra của AI: AI_RISK_SELECTION_UNVERIFIED, tra cứu tạm thời không khả dụng.']),
    ['Lưu ý của hệ thống: tra cứu tạm thời không khả dụng.'],
  )
})

test('truthful caveats are never dropped: OCR, incomplete screening, no legal verification, no citations, partial quote', () => {
  const caveats = [
    'Bản đọc OCR có thể chưa chính xác ở trang 2.',
    '1 điều khoản chưa được sàng lọc đầy đủ; chưa có kết luận về các điều khoản này.',
    'Sàng lọc không phải là xác minh pháp lý.',
    'Không có tài liệu pháp luật tham khảo nào được đưa vào báo cáo; nhận xét chỉ dựa trên nội dung hợp đồng.',
    'Trích dẫn chỉ là một phần của điều khoản.',
  ]
  assert.deepEqual(userFacingLimitations([...caveats, 'Cờ kiểm tra của AI: AI_RISK_ITEM_REJECTED.']), caveats)
})

test('only exact repeats are folded; similar but different warnings both stay', () => {
  assert.deepEqual(userFacingLimitations(['A.', 'A.', 'A khác.']), ['A.', 'A khác.'])
})

const entry = (over: Partial<CoverageEntry>): CoverageEntry => ({
  clause_id: 'c-1', article_number: 3, segments: [], outcome: 'risk_accepted', completion: 'complete', incomplete_reasons: [],
  source: 'clear', finding_id: null, quote: null, quote_scope: 'none', ...over,
} as CoverageEntry)

test('incomplete and OCR-uncertain are extra badges that can sit on any outcome', () => {
  assert.deepEqual(coverageBadges(entry({})), [])
  assert.deepEqual(coverageBadges(entry({ completion: 'incomplete', source: 'ocr_uncertain' })), ['Chưa sàng lọc đầy đủ', 'Bản đọc OCR chưa chắc chắn'])
  assert.deepEqual(coverageBadges(entry({ outcome: 'no_risk_selected', source: 'ocr_uncertain' })), ['Bản đọc OCR chưa chắc chắn'])
})

test('summary: the four outcomes add up to the clauses; incomplete/OCR are overlapping marks, not more clauses', () => {
  const report = canonicalV11Example.report
  assert.ok(report && report.schema_version === '1.1')
  const { outcomes, marks } = coverageSummaryGroups(report.coverage.summary)
  assert.deepEqual(outcomes.map((item) => item.label), ['Có điểm cần làm rõ', 'Gợi ý của AI bị loại', 'Chưa ghi nhận điểm cần chú ý', 'Chưa được sàng lọc'])
  assert.equal(outcomes.reduce((sum, item) => sum + item.count, 0), report.coverage.items.length)
  assert.deepEqual(marks.map((item) => item.label), ['Chưa sàng lọc đầy đủ', 'Bản đọc OCR chưa chắc chắn'])
})

test('clause labels and the finding link name the clause; ids are stable and safe', () => {
  assert.equal(clauseLabel(3), 'Điều 3')
  assert.equal(clauseLabel(null), 'Điều khoản không có số')
  assert.equal(findingLinkLabel(3), 'Xem phân tích Điều 3')
  assert.equal(findingLinkLabel(null), 'Xem phân tích điều khoản này')
  assert.equal(coverageDomId('a b/c'), 'report-coverage-a_b_c')
  assert.equal(coverageDomId('a b/c'), coverageDomId('a b/c'))
})

test('reference passages: the section title is exactly "Tài liệu tham khảo" and no text hints at a verified basis', async () => {
  const text = await import('../../src/features/contract-review/reportText.ts')
  assert.equal(text.REFERENCE_HEADING, 'Tài liệu tham khảo')
  assert.equal('REFERENCE_BADGE' in text, false)
  assert.equal('NO_LEGAL_REFERENCES' in text, false)
  // The one neutral note keeps the honest signal without a badge: not a legal basis, applicability not checked.
  assert.match(text.REFERENCE_NOTE, /Chưa phải căn cứ pháp lý đã xác minh/)
  assert.match(text.REFERENCE_NOTE, /chưa được kiểm tra có áp dụng/)
  assert.doesNotMatch(`${text.REFERENCE_HEADING} ${text.REFERENCE_NOTE}`, /xác minh tính áp dụng/i)
})
