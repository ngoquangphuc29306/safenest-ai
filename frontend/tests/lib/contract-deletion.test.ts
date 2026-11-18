// PURE: no network, no mock. Checks the 404-is-success rule and the exact deletion copy.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../../src/lib/api/client.ts'
import { DELETION_ACCEPTED_TEXT, deletionConfirmText, isAlreadyGone } from '../../src/features/contracts/deletion.ts'

const http = (status: number) => new ApiError({ kind: 'http', status, code: 'X' })

test('isAlreadyGone is true only for a 404 ApiError', () => {
  assert.equal(isAlreadyGone(http(404)), true)
})

test('isAlreadyGone is false for every other failure', () => {
  for (const status of [401, 409, 429, 500, 503]) assert.equal(isAlreadyGone(http(status)), false, String(status))
  assert.equal(isAlreadyGone(new ApiError({ kind: 'network', status: 0, code: 'NETWORK_ERROR' })), false)
  assert.equal(isAlreadyGone(new ApiError({ kind: 'invalid_response', status: 200, code: 'INVALID_RESPONSE' })), false)
  assert.equal(isAlreadyGone(new Error('404')), false)
  assert.equal(isAlreadyGone(undefined), false)
})

test('confirmation copy is verbatim and names the file', () => {
  assert.equal(
    deletionConfirmText('hop-dong.pdf'),
    'Xóa “hop-dong.pdf”? Hợp đồng và mọi báo cáo phân tích sẽ bị xóa và không thể khôi phục. Nếu hợp đồng đang được phân tích, quá trình đó sẽ dừng.',
  )
})

test('accepted copy is verbatim and never claims physical deletion finished', () => {
  assert.equal(
    DELETION_ACCEPTED_TEXT,
    'Đã nhận yêu cầu xóa. Hợp đồng và báo cáo không còn truy cập được; dữ liệu đang được xóa khỏi hệ thống.',
  )
  assert.equal(DELETION_ACCEPTED_TEXT.includes('đã xóa xong'), false)
  assert.equal(DELETION_ACCEPTED_TEXT.includes('vĩnh viễn'), false)
})
