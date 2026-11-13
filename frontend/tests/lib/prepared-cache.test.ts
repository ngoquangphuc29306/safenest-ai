import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createPreparedCache } from '../../src/features/contract-review/pages/preparedCache.ts'

const file = (name: string) => new File(['x'], name)

test('get returns the same File instance for the same signature', () => {
  const cache = createPreparedCache()
  const f = file('a.pdf')
  cache.set('sig', f)
  assert.equal(cache.get('sig'), f)
})

test('different signature returns undefined', () => {
  const cache = createPreparedCache()
  cache.set('sig', file('a.pdf'))
  assert.equal(cache.get('other'), undefined)
})

test('set with a new signature replaces the single slot', () => {
  const cache = createPreparedCache()
  const f2 = file('b.pdf')
  cache.set('one', file('a.pdf'))
  cache.set('two', f2)
  assert.equal(cache.get('one'), undefined)
  assert.equal(cache.get('two'), f2)
})

test('clear empties the slot', () => {
  const cache = createPreparedCache()
  cache.set('sig', file('a.pdf'))
  cache.clear()
  assert.equal(cache.get('sig'), undefined)
})
