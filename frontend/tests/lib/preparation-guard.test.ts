import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createPreparationGuard } from '../../src/features/contract-review/pages/preparationGuard.ts'

test('second begin while a run is active returns null', () => {
  const guard = createPreparationGuard()
  assert.ok(guard.begin('a'))
  assert.equal(guard.begin('a'), null)
})

test('cancel aborts and blocks claim, but begin stays null until end()', () => {
  const guard = createPreparationGuard()
  const run = guard.begin('a')!
  guard.cancel()
  assert.equal(run.signal.aborted, true)
  assert.equal(run.claim(), false)
  assert.equal(guard.busy, true)
  assert.equal(guard.begin('a'), null)
  run.end()
  assert.equal(guard.busy, false)
  assert.ok(guard.begin('a'))
})

test('cancel with no run is a no-op and begin still works', () => {
  const guard = createPreparationGuard()
  assert.doesNotThrow(() => guard.cancel())
  assert.doesNotThrow(() => guard.cancel())
  assert.ok(guard.begin('a'))
})

test('claim is true exactly once', () => {
  const run = createPreparationGuard().begin('a')!
  assert.equal(run.claim(), true)
  assert.equal(run.claim(), false)
})

test('claim after abort is always false', () => {
  const guard = createPreparationGuard()
  const run = guard.begin('a')!
  guard.cancel()
  assert.equal(run.claim(), false)
  assert.equal(run.claim(), false)
})

test('stale run cannot claim after a newer run begins', async () => {
  const guard = createPreparationGuard()
  const run1 = guard.begin('a')!
  const slow = new Promise<void>((resolve) => setTimeout(resolve, 5))
  guard.cancel()
  run1.end()
  const run2 = guard.begin('b')!
  await slow
  assert.equal(run1.claim(), false)
  assert.equal(run2.claim(), true)
})

test('stale end() does not release a newer run', () => {
  const guard = createPreparationGuard()
  const run1 = guard.begin('a')!
  run1.end()
  const run2 = guard.begin('b')!
  run1.end()
  assert.equal(guard.busy, true)
  assert.equal(run2.signal.aborted, false)
})

test('guard instances are independent', () => {
  const g1 = createPreparationGuard()
  const g2 = createPreparationGuard()
  assert.ok(g1.begin('a'))
  assert.ok(g2.begin('a'))
  g1.cancel()
  assert.equal(g2.busy, true)
})
