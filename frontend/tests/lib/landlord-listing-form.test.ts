// Pure rules of the landlord listing form (D1-D5). No React, no network.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { ManagedVersion } from '../../src/lib/api/landlordApi.ts'
import {
  AVAILABILITY, EMPTY_FORM, composeDescription, firstInvalidField, formFromVersion, isDirty, parseDescription, toDraftBody, toPatchBody, validateForm,
  type ListingFormValues,
} from '../../src/features/landlord/listingForm.ts'

const valid: ListingFormValues = { ...EMPTY_FORM, title: ' Phòng A ', roomType: 'Phòng trọ', area: '25', province: 'Hà Nội', address: '1 Lê Lợi', rent: '2500000', description: 'Gần trường', amenities: ['Wi-Fi'] }
const version = (over: Partial<ManagedVersion> = {}): ManagedVersion => ({
  id: 'v', version_number: 1, status: 'draft', title: 'Phòng A', description: 'Loại phòng: Phòng trọ\n\nGần trường', address_line: '1 Lê Lợi', province: 'Hà Nội',
  district: null, ward: null, rent_vnd: 2500000, deposit_vnd: null, area_m2: '25.00', availability: 'available', available_from: null, amenities: ['Wi-Fi'],
  rejection_reason: null, images: [], costs: [], ...over,
})

test('D1 room type round trips through the first line of the description', () => {
  for (const roomType of ['Phòng trọ', 'Căn hộ', 'Nhà nguyên căn']) {
    for (const description of ['', 'một dòng', 'nhiều\n\ndòng\nvăn bản']) {
      assert.deepEqual(parseDescription(composeDescription(roomType, description)), { roomType, description })
    }
  }
  assert.equal(composeDescription('', 'chỉ mô tả'), 'chỉ mô tả')
  assert.equal(composeDescription('Căn hộ', 'x'), 'Loại phòng: Căn hộ\n\nx')
})

test('D1 an unknown first line leaves the description untouched', () => {
  for (const text of ['Loại phòng: Biệt thự\n\nx', 'loại phòng: Căn hộ\n\nx', 'Loại phòng: Căn hộ nhỏ\n\nx', 'x\nLoại phòng: Căn hộ', '']) {
    assert.deepEqual(parseDescription(text), { roomType: '', description: text })
  }
})

test('form loaded from a version restores room type, trims the area and keeps unknown amenities', () => {
  const form = formFromVersion(version({ area_m2: '25.50', amenities: ['Wi-Fi', 'wifi'], deposit_vnd: 1000000 }))
  assert.equal(form.roomType, 'Phòng trọ')
  assert.equal(form.description, 'Gần trường')
  assert.equal(form.area, '25.5')
  assert.equal(form.deposit, '1000000')
  assert.deepEqual(form.amenities, ['Wi-Fi', 'wifi'])
  assert.equal(formFromVersion(version({ area_m2: '25.00' })).area, '25')
  assert.equal(formFromVersion(version({ area_m2: '100.00' })).area, '100')
})

test('D2/D4 a PATCH body never carries availability, costs, owner or role; a new-listing body carries the availability constant', () => {
  const body = toPatchBody(valid)
  assert.ok(!('availability' in body), 'a PATCH must not overwrite the stored availability: this form has no field for it')
  assert.equal(toDraftBody(valid).availability, AVAILABILITY)
  assert.equal(toDraftBody(valid, [], undefined, 'reserved').availability, 'reserved', 'a new version keeps the previous availability')
  assert.equal(body.title, 'Phòng A')
  assert.equal(body.description, 'Loại phòng: Phòng trọ\n\nGần trường')
  assert.equal(body.rent_vnd, 2500000)
  assert.equal(body.deposit_vnd, null)
  assert.equal(body.area_m2, '25')
  assert.ok(!('costs' in body) && !('owner_id' in body) && !('role' in body) && !('images' in body))
  const draft = toDraftBody(valid, [{ media_id: 'm', display_order: 0, alt_text: null }])
  assert.equal(draft.images?.length, 1)
  assert.ok(!('costs' in draft))
  assert.equal(toDraftBody(valid, [], []).costs?.length, 0, 'costs are sent only when carried over explicitly')
})

test('draft validation requires exactly what the backend requires; the declaration and room type are for submit only (D3, D5)', () => {
  assert.deepEqual(validateForm(valid, 'draft', false), {})
  assert.deepEqual(validateForm({ ...valid, roomType: '' }, 'draft', false), {})
  const empty = validateForm(EMPTY_FORM, 'draft', false)
  assert.deepEqual(Object.keys(empty).sort(), ['address', 'area', 'province', 'rent', 'title'])
  const submit = validateForm({ ...valid, roomType: '' }, 'submit', false)
  assert.deepEqual(Object.keys(submit).sort(), ['declaration', 'roomType'])
  assert.deepEqual(validateForm(valid, 'submit', true), {})
})

test('length, number and decimal limits', () => {
  assert.ok(validateForm({ ...valid, title: 'x'.repeat(201) }, 'draft', false).title)
  assert.equal(validateForm({ ...valid, title: 'x'.repeat(200) }, 'draft', false).title, undefined)
  assert.ok(validateForm({ ...valid, province: 'x'.repeat(201) }, 'draft', false).province)
  assert.ok(validateForm({ ...valid, address: 'x'.repeat(201) }, 'draft', false).address)
  for (const area of ['0', '-1', 'abc', '1.234', '1e3', '100000000']) assert.ok(validateForm({ ...valid, area }, 'draft', false).area, area)
  for (const area of ['0.5', '25.25', '99999999.99']) assert.equal(validateForm({ ...valid, area }, 'draft', false).area, undefined, area)
  for (const rent of ['0', '-5', '1.5', '', '9'.repeat(20)]) assert.ok(validateForm({ ...valid, rent }, 'draft', false).rent, rent)
  assert.ok(validateForm({ ...valid, deposit: '-1' }, 'draft', false).deposit)
  assert.equal(validateForm({ ...valid, deposit: '0' }, 'draft', false).deposit, undefined)
})

test('first invalid field follows the visual order', () => {
  assert.equal(firstInvalidField(validateForm(EMPTY_FORM, 'submit', false)), 'title')
  assert.equal(firstInvalidField({}), null)
  assert.equal(firstInvalidField({ rent: 'x', province: 'y' }), 'province')
})

test('D9 dirty compares with the saved snapshot, ignoring what the server would trim', () => {
  const saved = formFromVersion(version())
  assert.equal(isDirty(saved, saved), false)
  assert.equal(isDirty({ ...saved, title: ' Phòng A ' }, saved), false)
  assert.equal(isDirty({ ...saved, area: '25.0' }, saved), false)
  assert.equal(isDirty({ ...saved, amenities: ['Wi-Fi'].slice().reverse() }, saved), false)
  assert.equal(isDirty({ ...saved, title: 'Phòng B' }, saved), true)
  assert.equal(isDirty({ ...saved, amenities: [] }, saved), true)
  assert.equal(isDirty({ ...saved, roomType: 'Căn hộ' }, saved), true)
  assert.equal(isDirty(EMPTY_FORM, EMPTY_FORM), false)
})
