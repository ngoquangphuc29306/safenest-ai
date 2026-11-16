import assert from 'node:assert/strict'
import { test } from 'node:test'
import { accountErrorMessage, loadingHint, SLOW_HINT_MS, ESCAPE_HINT_MS } from '../../src/app/accountLoadingText.ts'

test('loadingHint: none, then slow after 8 s, then escape after 20 s', () => {
  assert.equal(SLOW_HINT_MS, 8_000)
  assert.equal(ESCAPE_HINT_MS, 20_000)
  assert.equal(loadingHint(0), 'none')
  assert.equal(loadingHint(7_999), 'none')
  assert.equal(loadingHint(8_000), 'slow')
  assert.equal(loadingHint(19_999), 'slow')
  assert.equal(loadingHint(20_000), 'escape')
  assert.equal(loadingHint(120_000), 'escape')
})

test('accountErrorMessage: unreachable/5xx say the server may be starting; 403 and the rest keep their text', () => {
  const starting = 'Máy chủ chưa phản hồi (có thể đang khởi động). Vui lòng thử lại.'
  assert.equal(accountErrorMessage(0), starting)
  assert.equal(accountErrorMessage(500), starting)
  assert.equal(accountErrorMessage(503), starting)
  assert.equal(accountErrorMessage(403), 'Tài khoản của bạn chưa được phép dùng chức năng này.')
  assert.equal(accountErrorMessage(404), 'Không thể tải thông tin tài khoản. Vui lòng thử lại.')
})
