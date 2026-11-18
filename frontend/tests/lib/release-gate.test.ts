// Release gate decisions (G-PRIV stays BLOCKED: DATA_NOTICE is a demo notice, never approved here).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { DATA_NOTICE, type DataNotice } from '../../src/features/contract-review/pages/dataNotice.ts'
import { noticeGateFailure, noticeGateMode, type GateEnv } from '../../src/features/contract-review/pages/releaseGate.ts'

test('noticeGateMode follows the ordered rules', () => {
  const rows: Array<[string, GateEnv, boolean, string]> = [
    ['forced', { SAFENEST_REQUIRE_APPROVED_NOTICE: 'true' }, true, 'forced'],
    ['forced overrides preview', { SAFENEST_REQUIRE_APPROVED_NOTICE: 'true', VERCEL: '1', VERCEL_ENV: 'preview' }, true, 'forced'],
    ['TRUE does not force', { SAFENEST_REQUIRE_APPROVED_NOTICE: 'TRUE' }, false, 'not vercel'],
    ['1 does not force', { SAFENEST_REQUIRE_APPROVED_NOTICE: '1' }, false, 'not vercel'],
    [' true does not force', { SAFENEST_REQUIRE_APPROVED_NOTICE: ' true' }, false, 'not vercel'],
    ['preview', { VERCEL: '1', VERCEL_ENV: 'preview' }, false, 'vercel preview'],
    ['development', { VERCEL: '1', VERCEL_ENV: 'development' }, false, 'vercel development'],
    ['production', { VERCEL: '1', VERCEL_ENV: 'production' }, true, 'vercel production'],
    ['env missing', { VERCEL: '1' }, true, 'vercel env missing'],
    ['env empty', { VERCEL: '1', VERCEL_ENV: '' }, true, 'vercel env missing'],
    ['env Production', { VERCEL: '1', VERCEL_ENV: 'Production' }, true, 'vercel env unknown'],
    ['env staging', { VERCEL: '1', VERCEL_ENV: 'staging' }, true, 'vercel env unknown'],
    ['not vercel', {}, false, 'not vercel'],
    ['VERCEL_ENV without VERCEL=1', { VERCEL_ENV: 'production' }, false, 'not vercel'],
    ['VERCEL=true + preview', { VERCEL: 'true', VERCEL_ENV: 'preview' }, false, 'vercel preview'],
    ['VERCEL=true + production', { VERCEL: 'true', VERCEL_ENV: 'production' }, true, 'vercel production'],
    ['VERCEL=true, env missing', { VERCEL: 'true' }, true, 'vercel env missing'],
    ['VERCEL empty is not vercel', { VERCEL: '', VERCEL_ENV: 'production' }, false, 'not vercel'],
  ]
  for (const [name, env, on, reason] of rows) assert.deepEqual(noticeGateMode(env), { on, reason }, name)
})

const approved = (policyUrl: string | null, paragraphs: readonly string[] = ['x']): DataNotice => ({ status: 'approved', paragraphs, acknowledgementLabel: 'y', policyUrl })

test('noticeGateFailure reports status and policy URL state only', () => {
  const demo = noticeGateFailure(DATA_NOTICE)
  assert.ok(demo?.startsWith('Data-processing notice is not releasable: '))
  assert.ok(demo?.includes('status=demo') && demo.includes('policyUrl=missing'))
  for (const paragraph of DATA_NOTICE.paragraphs) assert.ok(!demo?.includes(paragraph))
  assert.equal(noticeGateFailure(approved('http://x.vn')), 'Data-processing notice is not releasable: status=approved, policyUrl=invalid')
  assert.equal(noticeGateFailure(approved('')), 'Data-processing notice is not releasable: status=approved, policyUrl=missing')
  assert.equal(noticeGateFailure(approved('https://policy.safenest.test/p', [])), 'Data-processing notice is not releasable: status=approved, policyUrl=ok, paragraphs=empty')
  assert.equal(noticeGateFailure({ ...approved(null, []), status: 'demo' }), 'Data-processing notice is not releasable: status=demo, policyUrl=missing, paragraphs=empty')
  assert.equal(noticeGateFailure(approved('https://policy.safenest.test/p')), null)
})
