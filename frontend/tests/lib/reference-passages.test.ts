// MOCK_VERIFIED: pure parsing/grouping of the optional `reference_passages` of a 1.1 report; no rendering, no backend.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  MAX_REFERENCE_PASSAGES,
  parseReferencePassages,
  passageLocation,
  passagesForFinding,
  sourceHost,
  unlinkedPassages,
} from '../../src/lib/api/referencePassages.ts'
import { parseReview } from '../../src/lib/api/reviewApi.ts'

const passage = (over: Record<string, unknown> = {}) => ({
  passage_id: 'ref-1', finding_id: 'finding-1', contract_article_number: 2, document_number: '27/2023/QH15', document_title: 'Luật Nhà ở',
  document_type: 'Luật', article_number: '172', clause_number: '2', point_label: null, article_heading: 'Điều 172. Đơn phương chấm dứt',
  excerpt: '2. Bên cho thuê nhà ở có quyền đơn phương chấm dứt thực hiện hợp đồng thuê nhà ở', excerpt_truncated: false,
  source_url: 'https://thuvienphapluat.vn/van-ban/Bat-dong-san/Luat-Nha-o-27-2023-QH15-528669.aspx', effective_from: '2024-08-01',
  corpus_version: 'dev-legal-rag-cloud', source_check: 'source_snapshot_checked', applicability: 'not_verified', structure_review_pending: false,
  ...over,
})
const ids = { review_id: '22222222-2222-4222-8222-222222222222', contract_id: '11111111-1111-4111-8111-111111111111', created_at: '2026-11-08T10:00:00Z', started_at: null, completed_at: null }
const review = (report: Record<string, unknown>) => ({ ...ids, status: 'completed', error_code: null, report })
const report11 = (extra: Record<string, unknown> = {}) => ({ schema_version: '1.1', input_quality: 'acceptable', findings: [], coverage: { summary: {} }, ...extra })

test('a valid passage is kept exactly, with the source link taken from its metadata', () => {
  const [kept] = parseReferencePassages([passage()])
  assert.equal(kept.document_number, '27/2023/QH15')
  assert.equal(kept.source_url, 'https://thuvienphapluat.vn/van-ban/Bat-dong-san/Luat-Nha-o-27-2023-QH15-528669.aspx')
  assert.equal(kept.applicability, 'not_verified')
  assert.equal(sourceHost(kept), 'thuvienphapluat.vn')
  assert.equal(passageLocation(kept), 'Điều 172, khoản 2')
  assert.equal(passageLocation(passage({ clause_number: '2', point_label: 'b' }) as never), 'Điều 172, khoản 2, điểm b')
  assert.equal(passageLocation(passage({ article_number: null }) as never), null)
})

test('anything that is not a faithful reference passage is dropped, never repaired or relabelled', () => {
  const bad = [
    passage({ applicability: 'verified' }), passage({ applicability: undefined }), passage({ source_check: 'verified' }),
    passage({ source_url: 'http://insecure.example/x' }), passage({ source_url: 'javascript:alert(1)' }), passage({ source_url: '' }),
    passage({ document_number: '' }), passage({ document_title: null }), passage({ excerpt: '   ' }), passage({ excerpt: 'x'.repeat(1501) }),
    passage({ passage_id: 'p-1' }), passage({ contract_article_number: 0 }), passage({ contract_article_number: 1.5 }),
    passage({ effective_from: '01/08/2024' }), passage({ excerpt_truncated: 'no' }), passage({ clause_number: 2 }), 'text', null, [],
  ]
  assert.deepEqual(parseReferencePassages(bad), [])
  assert.deepEqual(parseReferencePassages(undefined), [])
  assert.deepEqual(parseReferencePassages({ not: 'an array' }), [])
})

test('duplicates are dropped and the list is capped like the backend', () => {
  assert.equal(parseReferencePassages([passage(), passage()]).length, 1)
  const many = Array.from({ length: 40 }, (_, n) => passage({ passage_id: `ref-${n + 1}` }))
  assert.equal(parseReferencePassages(many).length, MAX_REFERENCE_PASSAGES)
})

test('passages are grouped by the finding of their clause; the rest are shown separately', () => {
  const list = parseReferencePassages([
    passage({ passage_id: 'ref-1', finding_id: 'finding-1' }), passage({ passage_id: 'ref-2', finding_id: 'finding-2' }),
    passage({ passage_id: 'ref-3', finding_id: null }), passage({ passage_id: 'ref-4', finding_id: 'finding-9' }),
  ])
  assert.deepEqual(passagesForFinding(list, 'finding-1').map((p) => p.passage_id), ['ref-1'])
  assert.deepEqual(unlinkedPassages(list, ['finding-1', 'finding-2']).map((p) => p.passage_id), ['ref-3', 'ref-4'])
})

test('parseReview: a 1.1 report keeps valid passages, drops bad ones, and a report without the field still opens', () => {
  const kept = parseReview(review(report11({ reference_passages: [passage(), passage({ passage_id: 'ref-2', applicability: 'verified' })] })))
  const report = kept.report as { reference_passages?: unknown[] }
  assert.equal(report.reference_passages?.length, 1)
  const old = parseReview(review(report11())).report as Record<string, unknown>
  assert.equal('reference_passages' in old, false)                       // a stored pre-Cloud-4G report is returned as it is
  const v10 = parseReview(review({ schema_version: '1.0', input_quality: 'acceptable', findings: [] })).report as Record<string, unknown>
  assert.equal('reference_passages' in v10, false)
})

test('parseReview: passages never turn into legal references or change the lifecycle checks', () => {
  const parsed = parseReview(review(report11({ reference_passages: [passage()], findings: [] })))
  assert.equal(parsed.status, 'completed')
  assert.throws(() => parseReview(review({ ...report11({ reference_passages: [passage()] }), input_quality: 'degraded' })))
})
