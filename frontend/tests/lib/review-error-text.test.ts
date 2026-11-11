// MOCK_VERIFIED: pure display text; no rendering, no backend. W1-T4: user-facing wording per terminal review state.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { hasReport, reviewErrorText, reviewStatusDescription, reviewStatusLabel } from '../../src/features/contract-review/reportText.ts'
import { parseReview } from '../../src/lib/api/reviewApi.ts'
import type { ReviewErrorCode, ReviewStatus } from '../../src/features/contract-review/types.ts'

const CODES: ReviewErrorCode[] = ['DOCUMENT_UNREADABLE', 'SCHEMA_VALIDATION_FAILED', 'LLM_TIMEOUT', 'PIPELINE_ERROR', 'REVIEW_CANCELLED']
const STATUSES: ReviewStatus[] = ['queued', 'processing', 'completed', 'needs_attention', 'failed', 'cancelled']
const RID = '22222222-2222-4222-8222-222222222222'
const CID = '11111111-1111-4111-8111-111111111111'
const base = { review_id: RID, contract_id: CID, created_at: '2026-11-11T02:00:00Z', started_at: null, completed_at: null }

test('every backend error code has plain Vietnamese wording and never shows an internal identifier', () => {
  for (const code of CODES) {
    const text = reviewErrorText[code]
    assert.ok(text.length > 15, code)
    assert.doesNotMatch(text, /PIPELINE_|CoverageInvalid|Traceback|Exception|SCHEMA_|LLM_|uuid|[0-9a-f]{8}-[0-9a-f]{4}/i, code)
  }
  for (const status of STATUSES) assert.ok(reviewStatusLabel[status] && reviewStatusDescription[status], status)
})

test('an unreadable or over-size document is explained as a document problem the user can act on', () => {
  const text = reviewErrorText.DOCUMENT_UNREADABLE
  assert.match(text, /trang/)                       // pages: too many pages or a page that is too large is covered by this existing code
  assert.match(text, /rõ nét|ngắn/)                  // something the user can do: a clearer or shorter file
  assert.doesNotMatch(text, /\b\d+\s*trang\b/)       // no page number: the policy value is not final (plan §6.1)
})

test('failed and needs_attention are different outcomes: a failed review never offers a report, an attention review with a report does', () => {
  assert.equal(hasReport('failed'), false)
  assert.equal(hasReport('cancelled'), false)
  assert.equal(hasReport('queued'), false)
  assert.equal(hasReport('needs_attention'), true)
  assert.equal(hasReport('completed'), true)
  assert.notEqual(reviewStatusDescription.failed, reviewStatusDescription.needs_attention)
  assert.match(reviewStatusDescription.failed, /không có báo cáo/)
  assert.match(reviewStatusDescription.needs_attention, /không phải lỗi của ứng dụng/)
})

test('the backend matrix only allows an error code with the statuses the wording above is written for', () => {
  const failed = parseReview({ ...base, status: 'failed', error_code: 'PIPELINE_ERROR', report: null })
  assert.equal(failed.status, 'failed')
  assert.equal(failed.report, null)
  const unreadable = parseReview({ ...base, status: 'needs_attention', error_code: 'DOCUMENT_UNREADABLE', report: null })
  assert.equal(unreadable.error_code, 'DOCUMENT_UNREADABLE')
  assert.equal(unreadable.report, null)                 // needs_attention without a report is possible, and hasReport() is true for the status:
  // the screens must also check that a report exists (ProcessingScreen: canViewReport requires onViewReport, which is only given with a report)
  for (const bad of [
    { status: 'completed', error_code: 'PIPELINE_ERROR', report: null },
    { status: 'failed', error_code: 'DOCUMENT_UNREADABLE', report: null },
    { status: 'failed', error_code: null, report: null },
  ]) assert.throws(() => parseReview({ ...base, ...bad }))
})
