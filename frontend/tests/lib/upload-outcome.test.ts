import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../../src/lib/api/client.ts'
import { isUploadOutcomeUnknown } from '../../src/features/contract-review/pages/uploadOutcome.ts'

const http = (status: number) => new ApiError({ kind: 'http', status, code: `HTTP_${status}` })

test('a lost or unusable answer means the upload may have completed', () => {
  assert.equal(isUploadOutcomeUnknown(new ApiError({ kind: 'network', status: 0, code: 'NETWORK_ERROR' })), true)
  assert.equal(isUploadOutcomeUnknown(new ApiError({ kind: 'network', status: 0, code: 'REQUEST_TIMEOUT' })), true)
  // The body of a 201 was cut off while reading: a status arrived, the contract may exist.
  assert.equal(isUploadOutcomeUnknown(new ApiError({ kind: 'network', status: 201, code: 'NETWORK_ERROR' })), true)
  assert.equal(isUploadOutcomeUnknown(new ApiError({ kind: 'invalid_response', status: 201, code: 'INVALID_RESPONSE' })), true)
  for (const status of [408, 502, 503, 504]) assert.equal(isUploadOutcomeUnknown(http(status)), true, String(status))
})

test('a definite refusal means nothing was stored', () => {
  for (const status of [400, 401, 403, 404, 413, 415, 422, 429, 500]) assert.equal(isUploadOutcomeUnknown(http(status)), false, String(status))
})

test('anything that is not an API failure is not an ambiguous upload', () => {
  assert.equal(isUploadOutcomeUnknown(new Error('boom')), false)
  assert.equal(isUploadOutcomeUnknown(new DOMException('aborted', 'AbortError')), false)
  assert.equal(isUploadOutcomeUnknown(undefined), false)
})
