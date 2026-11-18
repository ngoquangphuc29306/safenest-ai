// MOCK_VERIFIED: pure form rules and error wording; no rendering, no backend.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { canSubmit, moderationErrorText } from '../../src/features/admin/moderationForm.ts'
import { ApiError } from '../../src/lib/api/client.ts'

test('approve never needs a reason', () => {
  assert.equal(canSubmit('approved', ''), true)
})

test('reject and needs_more_info need 1-200 characters after trim', () => {
  for (const decision of ['rejected', 'needs_more_info'] as const) {
    assert.equal(canSubmit(decision, ''), false)
    assert.equal(canSubmit(decision, '  \n '), false)
    assert.equal(canSubmit(decision, 'a'), true)
    assert.equal(canSubmit(decision, 'a'.repeat(200)), true)
    assert.equal(canSubmit(decision, `  ${'a'.repeat(200)}  `), true)
    assert.equal(canSubmit(decision, 'a'.repeat(201)), false)
  }
})

test('error wording: 409 and 403 have moderation copy, the rest is the landlord wording', () => {
  assert.equal(moderationErrorText(new ApiError({ kind: 'http', status: 409, code: 'X' })), 'Tin này đã được xử lý bởi người khác.')
  assert.equal(moderationErrorText(new ApiError({ kind: 'http', status: 403, code: 'X' })), 'Tài khoản không có quyền quản trị.')
  assert.match(moderationErrorText(new ApiError({ kind: 'http', status: 422, code: 'X' })), /Thông tin chưa hợp lệ/)
  assert.match(moderationErrorText(new Error('boom')), /Đã xảy ra lỗi/)
})
