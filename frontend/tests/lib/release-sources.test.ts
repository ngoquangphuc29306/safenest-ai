import assert from 'node:assert/strict'
import { test } from 'node:test'
import { shouldReleaseSources } from '../../src/features/contract-review/pages/releaseSources.ts'

test('sources are kept while a retry may still need the same File', () => {
  for (const phase of ['idle', 'working', 'error'] as const) assert.equal(shouldReleaseSources(phase), false, phase)
  // A polling failure after these can still be retried with the same contract and Idempotency-Key.
  assert.equal(shouldReleaseSources('review', 'queued'), false)
  assert.equal(shouldReleaseSources('review', 'processing'), false)
})

test('a terminal review no longer needs the sources', () => {
  for (const status of ['completed', 'needs_attention', 'failed', 'cancelled'] as const) {
    assert.equal(shouldReleaseSources('review', status), true, status)
  }
})
