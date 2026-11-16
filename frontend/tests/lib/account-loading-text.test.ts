import assert from 'node:assert/strict'
import { test } from 'node:test'
import { accountErrorMessage, loadingHint, SLOW_HINT_MS, ESCAPE_HINT_MS, SLOW_HINT_TEXT } from '../../src/app/accountLoadingText.ts'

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

test('accountErrorMessage: timeout, no connection and server-unavailable are told apart; 403 and the rest keep their text', () => {
  assert.equal(accountErrorMessage(0, 'REQUEST_TIMEOUT'), 'Máy chủ phản hồi quá chậm. Vui lòng thử lại.')
  assert.equal(accountErrorMessage(0, 'NETWORK_ERROR'), 'Không kết nối được tới máy chủ. Hãy kiểm tra mạng rồi thử lại.')
  assert.equal(accountErrorMessage(0), 'Không kết nối được tới máy chủ. Hãy kiểm tra mạng rồi thử lại.')
  for (const status of [502, 503, 504]) assert.equal(accountErrorMessage(status), 'Máy chủ tạm thời không khả dụng. Vui lòng thử lại sau ít phút.')
  assert.equal(accountErrorMessage(500), 'Máy chủ gặp lỗi. Vui lòng thử lại.')
  assert.equal(accountErrorMessage(403), 'Tài khoản của bạn chưa được phép dùng chức năng này.')
  assert.equal(accountErrorMessage(404), 'Không thể tải thông tin tài khoản. Vui lòng thử lại.')
})

test('the slow-start hint does not claim a cold start', () => {
  assert.doesNotMatch(SLOW_HINT_TEXT, /khởi động/)
  assert.match(SLOW_HINT_TEXT, /phản hồi chậm/)
})
