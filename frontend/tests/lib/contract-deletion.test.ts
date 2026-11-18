// PURE: no network, no mock. Checks the 404-is-success rule and the exact deletion copy.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../../src/lib/api/client.ts'
import {
  DELETION_ACCEPTED_TEXT, canLoadMore, canStartDelete, deletionConfirmText, isAlreadyGone, keptCount, mergePage,
} from '../../src/features/contracts/deletion.ts'
import type { SavedContractRecord } from '../../src/features/contracts/types.ts'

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

const rec = (id: string) => ({ id }) as SavedContractRecord
const ids = (list: SavedContractRecord[]) => list.map((r) => r.id)
const none: ReadonlySet<string> = new Set()

test('mergePage appends new records in server order without duplicates', () => {
  assert.deepEqual(ids(mergePage([rec('a'), rec('b')], [rec('b'), rec('c'), rec('d')], none, false)), ['a', 'b', 'c', 'd'])
})

test('mergePage with replace starts from an empty list', () => {
  assert.deepEqual(ids(mergePage([rec('a')], [rec('x'), rec('y')], none, true)), ['x', 'y'])
})

test('mergePage never returns a deleted id, even when the server still sends it', () => {
  const deleted = new Set(['b'])
  assert.deepEqual(ids(mergePage([rec('a')], [rec('b'), rec('c')], deleted, false)), ['a', 'c'])
  assert.deepEqual(ids(mergePage([], [rec('b'), rec('c')], deleted, true)), ['c'])
})

test('canStartDelete is false while loading more or for an id already being removed', () => {
  assert.equal(canStartDelete({ loadingMore: true, removing: none }, 'a'), false)
  assert.equal(canStartDelete({ loadingMore: false, removing: new Set(['a']) }, 'a'), false)
  assert.equal(canStartDelete({ loadingMore: false, removing: new Set(['a']) }, 'b'), true)
  assert.equal(canStartDelete({ loadingMore: false, removing: none }, 'a'), true)
})

test('canLoadMore is false while a delete is in flight, loading, or at the end', () => {
  const ok = { loading: false, loadingMore: false, hasMore: true, removing: none }
  assert.equal(canLoadMore(ok), true)
  assert.equal(canLoadMore({ ...ok, removing: new Set(['a']) }), false)
  assert.equal(canLoadMore({ ...ok, loading: true }), false)
  assert.equal(canLoadMore({ ...ok, loadingMore: true }), false)
  assert.equal(canLoadMore({ ...ok, hasMore: false }), false)
})

test('keptCount counts only records that mergePage would keep', () => {
  const page = [rec('a'), rec('b'), rec('c')]
  assert.equal(keptCount(page, new Set(['b'])), 2)
  assert.equal(keptCount(page, none), 3)
})

test('next offset after a reload page containing a deleted id is offset + kept', () => {
  const page = [rec('a'), rec('b'), rec('c')]
  const deleted = new Set(['a'])
  assert.equal(0 + keptCount(page, deleted), mergePage([], page, deleted, true).length)
})
