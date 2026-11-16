// G-PRIV is BLOCKED: the demo notice below is NOT an approved privacy policy; the release gate is a manual check (RELEASE_GATE=1).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { DATA_NOTICE, isNoticeReleasable, type DataNotice } from '../../src/features/contract-review/pages/dataNotice.ts'

// The fake policy URL exists ONLY in this test.
const approved = (policyUrl: string | null): DataNotice => ({ status: 'approved', paragraphs: ['x'], acknowledgementLabel: 'y', policyUrl })

test('an unapproved notice is never releasable, even with a valid-looking URL', () => {
  for (const status of ['test-placeholder', 'demo'] as const) {
    assert.equal(isNoticeReleasable({ ...approved('https://policy.safenest.test/p'), status }), false, status)
  }
  assert.equal(DATA_NOTICE.status, 'demo')
  assert.equal(DATA_NOTICE.policyUrl, null)
})

test('approved notice needs a real https policy URL', () => {
  for (const bad of [null, '', 'http://x', 'javascript:alert(1)', 'data:text/html,x', 'https://example.org/p', 'https://example.com/p', 'https://localhost/p', 'not a url']) {
    assert.equal(isNoticeReleasable(approved(bad)), false, String(bad))
  }
  assert.equal(isNoticeReleasable({ ...approved('https://policy.safenest.test/p'), paragraphs: [] }), false)
  assert.equal(isNoticeReleasable(approved('https://policy.safenest.test/p')), true)
})

test('the demo notice is the owner-supplied text, with an unticked-by-default acknowledgement label', () => {
  assert.deepEqual([...DATA_NOTICE.paragraphs], [
    'SAFENEST AI sử dụng tài liệu bạn tải lên để hỗ trợ đọc và phân tích các điều khoản trong hợp đồng thuê trọ.',
    'Nội dung hợp đồng có thể được xử lý bằng công nghệ AI và lưu trữ trong hệ thống để bạn xem lại kết quả phân tích.',
    'Vui lòng không tải lên tài liệu chứa thông tin nhạy cảm không cần thiết.',
  ])
  assert.equal(DATA_NOTICE.acknowledgementLabel, 'Tôi đã đọc và hiểu thông báo xử lý dữ liệu trên.')
})

test('tripwire: the notice makes no storage-duration, security, sharing, deletion or compliance claims', () => {
  const text = [...DATA_NOTICE.paragraphs, DATA_NOTICE.acknowledgementLabel].join(' ')
  assert.doesNotMatch(text, /mã hóa|bảo mật tuyệt đối|không (bao giờ )?chia sẻ|tuân thủ|GDPR|sẽ bị xóa|xóa (vĩnh viễn|hoàn toàn)|lưu trong \d|\d+ ngày|an toàn tuyệt đối/i)
  assert.doesNotMatch(text, /THỬ NGHIỆM|chưa được duyệt/)
})

// Manual owner check: RELEASE_GATE=1 node --test --experimental-strip-types tests/lib/data-notice.test.ts
// Stays failing until the owner supplies an approved notice and an https policy URL (this demo text does NOT satisfy it).
test('release gate: the shipped notice is approved and releasable', { skip: process.env.RELEASE_GATE !== '1' }, () => {
  assert.equal(isNoticeReleasable(DATA_NOTICE), true)
})
