// Pure form <-> API mapping for the landlord listing editor (no React, testable with `node --test`).
// Design decisions D1-D5 of MS-3 live here:
//  D1 the backend has no room-type field, so it is the FIRST line of `description` ("Loại phòng: <value>", blank line, text).
//  D2 `availability` is required by the backend and has no UI: a NEW listing gets the constant AVAILABILITY; a PATCH never sends it
//     and a new version carries the previous version's value, so a stored availability is never overwritten.
//  D3 province and address are required (backend requires them). D4 costs are never edited here.
import type { ImageAttachment, ListingCost, ListingDraftBody, ListingPatchBody, ManagedVersion } from '../../lib/api/landlordApi.ts'

export const ROOM_TYPES = ['Phòng trọ', 'Căn hộ', 'Nhà nguyên căn'] as const
export const AVAILABILITY = 'available'
export const MAX_TEXT = 200

export interface ListingFormValues {
  title: string
  roomType: string
  area: string
  province: string
  address: string
  rent: string
  deposit: string
  description: string
  amenities: string[]
}

export const EMPTY_FORM: ListingFormValues = { title: '', roomType: '', area: '', province: '', address: '', rent: '', deposit: '', description: '', amenities: [] }

export type FormField = 'title' | 'roomType' | 'area' | 'province' | 'address' | 'rent' | 'deposit' | 'declaration'
export type FormErrors = Partial<Record<FormField, string>>
/** Order in which the first invalid field receives focus. */
export const FIELD_ORDER: FormField[] = ['title', 'roomType', 'area', 'province', 'address', 'rent', 'deposit', 'declaration']

const ROOM_TYPE_LINE = new RegExp(`^Loại phòng: (${ROOM_TYPES.join('|')})(?:\\r?\\n\\r?\\n|\\r?\\n|$)([\\s\\S]*)$`)

const ANY_ROOM_TYPE_LINE = /^Loại phòng:[^\r\n]*(?:\r?\n){0,2}/

export function composeDescription(roomType: string, description: string): string {
  // Any leading "Loại phòng: …" line already in the text is replaced, so repeated saves can never stack the line.
  return roomType ? `Loại phòng: ${roomType}\n\n${description.replace(ANY_ROOM_TYPE_LINE, '')}` : description
}

/** Reads the room type back. A first line that is not exactly one of the three known values leaves the text untouched. */
export function parseDescription(stored: string): { roomType: string; description: string } {
  const match = ROOM_TYPE_LINE.exec(stored)
  return match ? { roomType: match[1], description: match[2] } : { roomType: '', description: stored }
}

/** "25.00" -> "25", "25.50" -> "25.5": what the person would type. */
function areaForInput(value: string): string {
  return value.includes('.') ? value.replace(/0+$/, '').replace(/\.$/, '') : value
}

export function formFromVersion(version: ManagedVersion): ListingFormValues {
  const { roomType, description } = parseDescription(version.description)
  return {
    title: version.title, roomType, area: areaForInput(version.area_m2), province: version.province, address: version.address_line,
    rent: String(version.rent_vnd), deposit: version.deposit_vnd === null ? '' : String(version.deposit_vnd), description, amenities: [...version.amenities],
  }
}

/** "007" -> "7", "025.5" -> "25.5": the number the server stores, so a typed leading zero is not an unsaved change. */
const withoutLeadingZeros = (value: string): string => value.replace(/^0+(?=\d)/, '')

/** Trims what the server would trim, so "dirty" never reports a difference the person cannot see. */
export function normalizeForm(form: ListingFormValues): ListingFormValues {
  return {
    title: form.title.trim(), roomType: form.roomType, area: withoutLeadingZeros(areaForInput(form.area.trim())), province: form.province.trim(), address: form.address.trim(),
    rent: withoutLeadingZeros(form.rent.trim()), deposit: withoutLeadingZeros(form.deposit.trim()), description: form.description.trim(), amenities: [...form.amenities].sort(),
  }
}

export function isDirty(form: ListingFormValues, saved: ListingFormValues): boolean {
  return JSON.stringify(normalizeForm(form)) !== JSON.stringify(normalizeForm(saved))
}

const MAX_AREA = 99999999.99

/** Draft rules are the backend's required fields; submit adds the room type and the declaration (D5). */
export function validateForm(form: ListingFormValues, mode: 'draft' | 'submit', declaration: boolean): FormErrors {
  const f = normalizeForm(form)
  const errors: FormErrors = {}
  if (!f.title) errors.title = 'Vui lòng nhập tên tin đăng.'
  else if (f.title.length > MAX_TEXT) errors.title = `Tên tin đăng tối đa ${MAX_TEXT} ký tự.`
  if (mode === 'submit' && !f.roomType) errors.roomType = 'Vui lòng chọn loại phòng.'
  if (!/^\d+(\.\d{1,2})?$/.test(f.area) || Number(f.area) <= 0 || Number(f.area) > MAX_AREA) errors.area = 'Nhập diện tích lớn hơn 0 m², tối đa 2 chữ số thập phân.'
  if (!f.province) errors.province = 'Vui lòng nhập tỉnh / thành phố.'
  else if (f.province.length > MAX_TEXT) errors.province = `Tối đa ${MAX_TEXT} ký tự.`
  if (!f.address) errors.address = 'Vui lòng nhập địa chỉ cụ thể.'
  else if (f.address.length > MAX_TEXT) errors.address = `Tối đa ${MAX_TEXT} ký tự.`
  if (!/^\d+$/.test(f.rent) || !Number.isSafeInteger(Number(f.rent)) || Number(f.rent) <= 0) errors.rent = 'Nhập giá thuê hợp lệ lớn hơn 0 đồng.'
  if (f.deposit && (!/^\d+$/.test(f.deposit) || !Number.isSafeInteger(Number(f.deposit)))) errors.deposit = 'Tiền đặt cọc phải là số nguyên không âm.'
  if (mode === 'submit' && !declaration) errors.declaration = 'Vui lòng xác nhận thông tin trước khi gửi duyệt.'
  return errors
}

export function firstInvalidField(errors: FormErrors): FormField | null {
  return FIELD_ORDER.find((field) => errors[field]) ?? null
}

/** The editable content as the API takes it. Never contains availability, costs, owner, role, district or coordinates. */
export function toPatchBody(form: ListingFormValues): ListingPatchBody {
  const f = normalizeForm(form)
  return {
    title: f.title, description: composeDescription(f.roomType, f.description), address_line: f.address, province: f.province,
    rent_vnd: Number(f.rent), deposit_vnd: f.deposit ? Number(f.deposit) : null, area_m2: f.area, amenities: f.amenities,
  }
}

/** A full body for POST. `availability` defaults to the constant for a brand-new listing; a new version passes the previous value. */
export function toDraftBody(form: ListingFormValues, images: ImageAttachment[] = [], costs?: ListingCost[], availability: string = AVAILABILITY): ListingDraftBody {
  const body = { ...toPatchBody(form), availability, images } as ListingDraftBody
  if (costs) body.costs = costs
  return body
}
