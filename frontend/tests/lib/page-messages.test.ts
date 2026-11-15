import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as m from '../../src/features/contract-review/pages/pageMessages.ts'

const records: Record<string, [Record<string, string>, string[]]> = {
  PAGE_PROBLEM_TEXT: [m.PAGE_PROBLEM_TEXT, ['unsupported-type', 'empty-file', 'decode-failed']],
  START_BLOCK_TEXT: [m.START_BLOCK_TEXT, ['nothing-selected', 'page-problem', 'thumbnails-pending', 'single-image-too-large', 'not-acknowledged']],
  PROCESSING_ERROR_TEXT: [m.PROCESSING_ERROR_TEXT, ['decode-failed', 'canvas-failed', 'encode-failed']],
  PDF_BUILD_ERROR_TEXT: [m.PDF_BUILD_ERROR_TEXT, ['no-pages', 'too-many-pages', 'too-large', 'failed']],
}

const allStrings = (): string[] => [
  ...Object.values(records).flatMap(([r]) => Object.values(r)),
  m.notAddedText(['a.jpg']),
  m.moveAnnouncement(1, 3),
  m.removeAnnouncement(1),
  m.UNSUPPORTED_MULTI_PAGE_TEXT,
  m.CAPACITY_FULL_TEXT,
  m.PREPARE_CANCELLED_TEXT,
  m.PREPARE_SETTLING_TEXT,
  m.UPLOAD_AMBIGUITY_NOTE,
  m.ACKNOWLEDGEMENT_HINT,
]

test('every record has exactly the expected keys with non-empty text', () => {
  for (const [name, [record, keys]] of Object.entries(records)) {
    assert.deepEqual(Object.keys(record).sort(), [...keys].sort(), name)
    for (const key of keys) assert.ok(record[key].trim().length > 0, `${name}.${key}`)
  }
})

test('no message makes an exactly-once or guarantee claim', () => {
  for (const text of allStrings()) assert.doesNotMatch(text, /đúng một lần|chắc chắn|đảm bảo|không bao giờ trùng|an toàn tuyệt đối/i)
})

test('specific message contents', () => {
  assert.match(m.PAGE_PROBLEM_TEXT['unsupported-type'], /HEIC/)
  assert.match(m.PAGE_PROBLEM_TEXT['unsupported-type'], /JPG/)
  // Covers every thumbnail failure (decode, canvas, encode timeout), so it must not claim the image is unreadable.
  assert.match(m.PAGE_PROBLEM_TEXT['decode-failed'], /Không xử lý được ảnh này trên thiết bị này/)
  assert.match(m.PAGE_PROBLEM_TEXT['decode-failed'], /bộ nhớ/)
  assert.match(m.PAGE_PROBLEM_TEXT['decode-failed'], /thêm lại/)
  assert.match(m.PAGE_PROBLEM_TEXT['decode-failed'], /chọn ảnh khác/)
  assert.doesNotMatch(m.PAGE_PROBLEM_TEXT['decode-failed'], /Không đọc được/)
  assert.match(m.START_BLOCK_TEXT['single-image-too-large'], /20 MiB/)
  assert.match(m.START_BLOCK_TEXT['single-image-too-large'], /20 Mpx/)
  assert.match(m.PDF_BUILD_ERROR_TEXT['too-large'], /20 MiB/)
  assert.match(m.PDF_BUILD_ERROR_TEXT['too-large'], /Chưa có gì được tải lên/)
  assert.match(m.UNSUPPORTED_MULTI_PAGE_TEXT, /PDF/)
  assert.match(m.CAPACITY_FULL_TEXT, /5/)
  assert.match(m.UPLOAD_AMBIGUITY_NOTE, /Hợp đồng/)
  assert.match(m.UPLOAD_AMBIGUITY_NOTE, /kiểm tra/)
  // Also shown for 502/503/504 answers, so it must not blame the connection.
  assert.match(m.UPLOAD_AMBIGUITY_NOTE, /Chưa xác nhận được kết quả tải lên/)
  assert.doesNotMatch(m.UPLOAD_AMBIGUITY_NOTE, /Kết nối|gián đoạn/i)
  const moved = m.moveAnnouncement(1, 3)
  assert.ok(moved.includes('1') && moved.includes('3'))
  assert.equal(m.removeAnnouncement(2), 'Đã xóa trang 2.')
  const notAdded = m.notAddedText(['a.jpg', 'b.jpg'])
  assert.ok(notAdded.includes('a.jpg') && notAdded.includes('b.jpg') && notAdded.includes('5'))
  assert.equal(m.PREPARE_SETTLING_TEXT, 'Đang dừng…')
  // Explains why Start is disabled; it must not read as an approval or a privacy promise.
  assert.match(m.ACKNOWLEDGEMENT_HINT, /xác nhận/)
  assert.doesNotMatch(m.ACKNOWLEDGEMENT_HINT, /duyệt|đồng ý|bảo mật|cam kết/i)
})
