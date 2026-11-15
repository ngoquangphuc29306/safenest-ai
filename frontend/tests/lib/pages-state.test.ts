import assert from 'node:assert/strict'
import { test } from 'node:test'
import { MAX_PAGES } from '../../src/features/contract-review/pages/limits.ts'
import type { ContractPage } from '../../src/features/contract-review/pages/types.ts'
import {
  emptyPages,
  isAtCapacity,
  pagesReducer,
  pagesSignature,
  planAddition,
} from '../../src/features/contract-review/pages/pagesState.ts'

const file = (name: string, type = 'image/jpeg', content = 'x') => new File([content], name, { type, lastModified: 1 })
const counter = () => {
  let n = 0
  return () => `id${++n}`
}
const page = (id: string): ContractPage => ({ id, file: file(`${id}.jpg`), warnings: [] })
const stateOf = (n: number) => ({ pages: Array.from({ length: n }, (_, i) => page(`p${i + 1}`)), notAdded: [] })

test('isAtCapacity false at 4, true at 5', () => {
  assert.equal(isAtCapacity(stateOf(4)), false)
  assert.equal(isAtCapacity(stateOf(5)), true)
})

test('planAddition: overflow files go to notAdded in order', () => {
  const files = ['a', 'b', 'c', 'd'].map((n) => file(`${n}.jpg`))
  const r = planAddition(3, files, counter())
  assert.equal(r.pages.length, 2)
  assert.deepEqual(r.notAdded, [{ name: 'c.jpg' }, { name: 'd.jpg' }])
  const full = planAddition(5, files.slice(0, 3), counter())
  assert.equal(full.pages.length, 0)
  assert.deepEqual(full.notAdded.map((f) => f.name), ['a.jpg', 'b.jpg', 'c.jpg'])
})

test('planAddition: HEIC/HEIF are unsupported pages that still use capacity', () => {
  const r = planAddition(0, [file('a.heic', 'image/heic'), file('b.HEIF', ''), file('c.jpg'), file('d.jpg'), file('e.jpg'), file('f.jpg')], counter())
  assert.equal(r.pages.length, 5)
  assert.equal(r.pages[0].problem, 'unsupported-type')
  assert.equal(r.pages[1].problem, 'unsupported-type')
  assert.equal(r.pages[2].problem, undefined)
  assert.deepEqual(r.notAdded, [{ name: 'f.jpg' }])
})

test('planAddition: empty type with jpg name is accepted; empty file flagged', () => {
  const r = planAddition(0, [file('IMG_1.jpg', ''), file('e.png', 'image/png', '')], counter())
  assert.equal(r.pages[0].problem, undefined)
  assert.equal(r.pages[1].problem, 'empty-file')
  assert.deepEqual(r.pages[0].warnings, [])
})

test('planAddition: no dedupe of identical metadata', () => {
  const r = planAddition(0, [file('a.jpg'), file('a.jpg')], counter())
  assert.equal(r.pages.length, 2)
  assert.notEqual(r.pages[0].id, r.pages[1].id)
})

test('reducer add accumulates notAdded, never exceeds MAX_PAGES, dismiss clears', () => {
  let s = pagesReducer(emptyPages, { type: 'add', pages: stateOf(4).pages, notAdded: [{ name: 'x' }] })
  s = pagesReducer(s, { type: 'add', pages: [page('q1'), page('q2')], notAdded: [{ name: 'y' }] })
  assert.equal(s.pages.length, MAX_PAGES)
  assert.deepEqual(s.notAdded.map((f) => f.name), ['x', 'y', 'q2.jpg'])
  s = pagesReducer(s, { type: 'add', pages: [page('z')], notAdded: [] })
  assert.equal(s.pages.length, MAX_PAGES)
  assert.deepEqual(s.notAdded.map((f) => f.name), ['x', 'y', 'q2.jpg', 'z.jpg'])
  assert.deepEqual(pagesReducer(s, { type: 'dismissNotAdded' }).notAdded, [])
})

test('reducer move/remove/clear/patch', () => {
  const s = stateOf(3)
  assert.equal(pagesReducer(s, { type: 'move', id: 'p1', direction: 'up' }), s)
  assert.equal(pagesReducer(s, { type: 'move', id: 'p3', direction: 'down' }), s)
  assert.deepEqual(pagesReducer(s, { type: 'move', id: 'p1', direction: 'down' }).pages.map((p) => p.id), ['p2', 'p1', 'p3'])
  assert.deepEqual(pagesReducer(s, { type: 'remove', id: 'p2' }).pages.map((p) => p.id), ['p1', 'p3'])
  assert.equal(pagesReducer(s, { type: 'clear' }).pages.length, 0)
  const p = pagesReducer(s, { type: 'patch', id: 'p2', patch: { problem: 'decode-failed', sourceSize: { width: 1, height: 2 } } })
  assert.equal(p.pages[1].problem, 'decode-failed')
  assert.equal(p.pages[0].problem, undefined)
})

test('pagesSignature changes on reorder/remove; state is not mutated', () => {
  const s = stateOf(3)
  const before = JSON.stringify(s)
  const sig = pagesSignature(s.pages)
  assert.equal(sig, 'p1|p2|p3')
  const moved = pagesReducer(s, { type: 'move', id: 'p1', direction: 'down' })
  const removed = pagesReducer(s, { type: 'remove', id: 'p1' })
  pagesReducer(s, { type: 'add', pages: [page('n')], notAdded: [] })
  pagesReducer(s, { type: 'patch', id: 'p1', patch: { problem: 'empty-file' } })
  assert.notEqual(pagesSignature(moved.pages), sig)
  assert.notEqual(pagesSignature(removed.pages), sig)
  assert.equal(JSON.stringify(s), before)
})

test('pagesSignature changes on every add/remove/move/clear, including a chain of operations', () => {
  const ids = counter()
  const steps: [string, (s: ReturnType<typeof stateOf>) => ReturnType<typeof stateOf>][] = [
    ['add', (s) => pagesReducer(s, { type: 'add', ...planAddition(s.pages.length, [file('a.jpg'), file('b.jpg'), file('c.jpg')], ids) })],
    ['move down', (s) => pagesReducer(s, { type: 'move', id: s.pages[0].id, direction: 'down' })],
    ['move up', (s) => pagesReducer(s, { type: 'move', id: s.pages[2].id, direction: 'up' })],
    ['remove', (s) => pagesReducer(s, { type: 'remove', id: s.pages[1].id })],
    ['add same file again', (s) => pagesReducer(s, { type: 'add', ...planAddition(s.pages.length, [file('a.jpg')], ids) })],
    ['clear', (s) => pagesReducer(s, { type: 'clear' })],
    ['add after clear', (s) => pagesReducer(s, { type: 'add', ...planAddition(s.pages.length, [file('a.jpg')], ids) })],
  ]
  let s = stateOf(0)
  const seen = new Set([pagesSignature(s.pages)])
  for (const [name, step] of steps) {
    const before = pagesSignature(s.pages)
    s = step(s)
    const after = pagesSignature(s.pages)
    assert.notEqual(after, before, name)
    // Ids are never reused, so no later state can collide with an earlier prepared PDF (except the empty list).
    if (after !== '') assert.equal(seen.has(after), false, name)
    seen.add(after)
  }
})

test('isAtCapacity follows the reducer: add to full, remove frees a slot, clear empties', () => {
  let s = pagesReducer(emptyPages, { type: 'add', ...planAddition(0, Array.from({ length: MAX_PAGES + 1 }, (_, i) => file(`${i}.jpg`)), counter()) })
  assert.equal(isAtCapacity(s), true)
  s = pagesReducer(s, { type: 'remove', id: s.pages[0].id })
  assert.equal(isAtCapacity(s), false)
  s = pagesReducer(s, { type: 'add', pages: [page('again')], notAdded: [] })
  assert.equal(isAtCapacity(s), true)
  assert.equal(isAtCapacity(pagesReducer(s, { type: 'clear' })), false)
})
