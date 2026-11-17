// Pure wording table for tenant-side room requests.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../../src/lib/api/client.ts'
import { describeLandlordError } from '../../src/features/landlord/landlordErrors.ts'
import { describeRoomError } from '../../src/features/safe-room/roomErrors.ts'

const http = (status: number, code = `HTTP_${status}`, retryAfterSeconds: number | null = null) => new ApiError({ kind: 'http', status, code, retryAfterSeconds })

test('public reads: same wording as the landlord screens for network, timeout, bad data, busy and 5xx', () => {
  const same = [
    new ApiError({ kind: 'network', status: 0, code: 'NETWORK_ERROR' }), new ApiError({ kind: 'network', status: 0, code: 'REQUEST_TIMEOUT' }),
    new ApiError({ kind: 'invalid_response', status: 200, code: 'INVALID_RESPONSE' }), http(429, 'RATE_LIMIT_EXCEEDED', 7), http(500), http(503, 'DEPENDENCY_UNAVAILABLE'),
  ]
  for (const error of same) assert.equal(describeRoomError(error), describeLandlordError(error), error.code)
})

test('public reads: never the landlord-only wording', () => {
  for (const error of [http(401), http(403), http(404), http(409), http(422), http(503, 'FEATURE_NOT_ENABLED'), new Error('boom SECRET')]) {
    const text = describeRoomError(error)
    assert.equal(text, 'Đã xảy ra lỗi. Vui lòng thử lại sau.')
  }
})
