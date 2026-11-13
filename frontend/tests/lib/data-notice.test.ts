// Task 14 (G-PRIV is BLOCKED): the notice is a TEST-ONLY placeholder; the release gate is a manual check (RELEASE_GATE=1).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { DATA_NOTICE, isNoticeReleasable, type DataNotice } from '../../src/features/contract-review/pages/dataNotice.ts'

// The fake policy URL exists ONLY in this test.
const approved = (policyUrl: string | null): DataNotice => ({ status: 'approved', paragraphs: ['x'], acknowledgementLabel: 'y', policyUrl })

test('a placeholder is never releasable, even with a valid-looking URL', () => {
  assert.equal(isNoticeReleasable({ ...approved('https://policy.safenest.test/p'), status: 'test-placeholder' }), false)
  assert.equal(DATA_NOTICE.status, 'test-placeholder')
  assert.equal(DATA_NOTICE.policyUrl, null)
})

test('approved notice needs a real https policy URL', () => {
  for (const bad of [null, '', 'http://x', 'javascript:alert(1)', 'data:text/html,x', 'https://example.org/p', 'https://example.com/p', 'https://localhost/p', 'not a url']) {
    assert.equal(isNoticeReleasable(approved(bad)), false, String(bad))
  }
  assert.equal(isNoticeReleasable({ ...approved('https://policy.safenest.test/p'), paragraphs: [] }), false)
  assert.equal(isNoticeReleasable(approved('https://policy.safenest.test/p')), true)
})

test('tripwire: the placeholder makes no storage, security, sharing or deletion claims', () => {
  const text = [...DATA_NOTICE.paragraphs, DATA_NOTICE.acknowledgementLabel].join(' ')
  assert.doesNotMatch(text, /mã hóa|bảo mật tuyệt đối|không (bao giờ )?chia sẻ|tuân thủ|GDPR|sẽ bị xóa|lưu trong \d|an toàn tuyệt đối/i)
  assert.match(text, /THỬ NGHIỆM/)
})

// Manual owner check: RELEASE_GATE=1 node --test --experimental-strip-types tests/lib/data-notice.test.ts
test('release gate: the shipped notice is approved and releasable', { skip: process.env.RELEASE_GATE !== '1' }, () => {
  assert.equal(isNoticeReleasable(DATA_NOTICE), true)
})
