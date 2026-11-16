// Lifecycle, status labels, error wording and the D1 repeated-save guarantee. No React, no network.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../../src/lib/api/client.ts'
import type { LandlordApi, ManagedListing, ManagedVersion } from '../../src/lib/api/landlordApi.ts'
import { EMPTY_FORM, composeDescription, formFromVersion, isDirty, parseDescription, toPatchBody, type ListingFormValues } from '../../src/features/landlord/listingForm.ts'
import { attachmentsMatch, createInFlightGuard, editorMode, saveImages, saveListing, submitListing } from '../../src/features/landlord/listingLifecycle.ts'
import { availabilityLabel, countByStatus, isPubliclyVisible, matchesTab, statusLabel, visibilityLabel } from '../../src/features/landlord/listingStatus.ts'
import { describeLandlordError, isFeatureDisabled, uploadFailure } from '../../src/features/landlord/landlordErrors.ts'

const L = '11111111-1111-4111-8111-111111111111'
const form: ListingFormValues = { ...EMPTY_FORM, title: 'A', roomType: 'Phòng trọ', area: '25', province: 'HN', address: 'x', rent: '1', description: 'mô tả' }
const ver = (over: Partial<ManagedVersion> = {}): ManagedVersion => ({
  id: 'v1', version_number: 1, status: 'draft', title: 'A', description: 'd', address_line: 'x', province: 'HN', district: null, ward: null, rent_vnd: 1, deposit_vnd: null,
  latitude: null, longitude: null, area_m2: '25.00', availability: 'available', available_from: null, amenities: [], rejection_reason: null, images: [], costs: [], ...over,
})
const listing = (...versions: ManagedVersion[]): ManagedListing => ({ id: L, landlord_visibility: 'visible', current_public_version_id: null, admin_blocked: false, created_at: 'x', versions, versions_has_more: false })

function fakeApi() {
  const calls: string[] = []
  const api = {
    createListing: async () => { calls.push('create'); return listing(ver()) },
    patchVersion: async () => { calls.push('patch'); return listing(ver()) },
    createVersion: async () => { calls.push('newversion'); return listing(ver({ id: 'v2', version_number: 2 })) },
    submitVersion: async () => { calls.push('submit'); return listing(ver({ status: 'pending_review' })) },
  } as unknown as LandlordApi
  return { calls, api }
}

test('D1 repeated load/edit/save cycles never stack or lose the room type line', () => {
  let stored = ''
  let current = { ...form, description: 'mô tả' }
  const types = ['Phòng trọ', 'Căn hộ', 'Căn hộ', 'Nhà nguyên căn', '', 'Phòng trọ']
  for (const roomType of types) {
    current = { ...current, roomType }
    stored = toPatchBody(current).description ?? ''
    assert.equal((stored.match(/Loại phòng:/g) ?? []).length, roomType ? 1 : 0, `after saving "${roomType}"`)
    const reloaded = formFromVersion(ver({ description: stored }))
    assert.equal(reloaded.roomType, roomType)
    assert.equal(reloaded.description, 'mô tả')
    current = reloaded
  }
  assert.equal(stored, 'Loại phòng: Phòng trọ\n\nmô tả')
  assert.equal(composeDescription('Căn hộ', 'Loại phòng: Phòng trọ\n\nmô tả'), 'Loại phòng: Căn hộ\n\nmô tả', 'an existing line is replaced')
  assert.equal(composeDescription('Căn hộ', 'Loại phòng: Biệt thự\nx'), 'Loại phòng: Căn hộ\n\nx')
  assert.deepEqual(parseDescription(composeDescription('', 'mô tả')), { roomType: '', description: 'mô tả' })
})

test('D7 mode follows the newest version', () => {
  assert.equal(editorMode(null), 'new')
  assert.equal(editorMode(listing(ver())), 'draft')
  for (const status of ['rejected', 'approved', 'withdrawn'] as const) assert.equal(editorMode(listing(ver({ status }))), 'reopen')
  assert.equal(editorMode(listing(ver({ status: 'pending_review' }))), 'pending')
  assert.equal(editorMode(listing(ver({ status: 'draft', id: 'new' }), ver({ status: 'rejected' }))), 'draft')
})

test('save calls create, patch or a new version, and refuses a pending version', async () => {
  const f = fakeApi()
  await saveListing(f.api, null, form, [])
  await saveListing(f.api, listing(ver()), form, [])
  await saveListing(f.api, listing(ver({ status: 'rejected' })), form, [])
  assert.deepEqual(f.calls, ['create', 'patch', 'newversion'])
  await assert.rejects(saveListing(f.api, listing(ver({ status: 'pending_review' })), form, []))
  await assert.rejects(saveImages(f.api, listing(ver({ status: 'rejected' })), []))
})

test('a new version from a rejected one carries the costs and the images', async () => {
  let body: { costs?: unknown[]; images?: unknown[] } = {}
  const api = { createVersion: async (_id: string, b: typeof body) => { body = b; return listing(ver()) } } as unknown as LandlordApi
  const cost = { cost_type: 'electricity', disclosure_status: 'unknown' as const, amount_vnd: null, billing_period: null, notes: null }
  await saveListing(api, listing(ver({ status: 'rejected', costs: [cost] })), form, [{ media_id: 'm', display_order: 0, alt_text: null }])
  assert.equal(body.costs?.length, 1)
  assert.equal(body.images?.length, 1)
})

test('submit: a clean draft submits only; a dirty draft or a rejected one saves first; pending is refused', async () => {
  const saved: ManagedListing[] = []
  let f = fakeApi()
  await submitListing(f.api, listing(ver()), form, [], false, (s) => saved.push(s))
  assert.deepEqual(f.calls, ['submit'])
  f = fakeApi()
  await submitListing(f.api, listing(ver()), form, [], true, (s) => saved.push(s))
  assert.deepEqual(f.calls, ['patch', 'submit'])
  f = fakeApi()
  await submitListing(f.api, listing(ver({ status: 'rejected' })), form, [], false, (s) => saved.push(s))
  assert.deepEqual(f.calls, ['newversion', 'submit'])
  f = fakeApi()
  await submitListing(f.api, null, form, [], true, (s) => saved.push(s))
  assert.deepEqual(f.calls, ['create', 'submit'])
  assert.equal(saved.length, 3)
  f = fakeApi()
  await assert.rejects(submitListing(f.api, listing(ver({ status: 'pending_review' })), form, [], false, () => undefined))
  assert.deepEqual(f.calls, [])
})

test('a failed submit still reports the saved listing', async () => {
  let reported = 0
  const api = { patchVersion: async () => listing(ver()), submitVersion: async () => { throw new ApiError({ kind: 'http', status: 409, code: 'INVALID_STATE' }) } } as unknown as LandlordApi
  await assert.rejects(submitListing(api, listing(ver()), form, [], true, () => { reported += 1 }))
  assert.equal(reported, 1)
})

test('double tap: the in-flight guard runs one job', async () => {
  const guard = createInFlightGuard()
  let runs = 0
  let release = () => {}
  const first = guard.run(async () => { runs += 1; await new Promise<void>((r) => { release = r }) })
  const second = await guard.run(async () => { runs += 1 })
  assert.equal(second.ran, false)
  release()
  assert.equal((await first).ran, true)
  assert.equal(runs, 1)
  assert.equal((await guard.run(async () => 1)).ran, true, 'free again after it settles, also after a failure')
  await assert.rejects(guard.run(async () => { throw new Error('x') }))
  assert.equal(guard.busy, false)
})

test('attachmentsMatch compares media ids in display order', () => {
  const v = ver({ images: [{ id: 'a', media_id: 'm2', display_order: 1, alt_text: null }, { id: 'b', media_id: 'm1', display_order: 0, alt_text: null }] })
  assert.equal(attachmentsMatch([{ media_id: 'm1', display_order: 0, alt_text: null }, { media_id: 'm2', display_order: 1, alt_text: null }], v), true)
  assert.equal(attachmentsMatch([{ media_id: 'm2', display_order: 0, alt_text: null }], v), false)
  assert.equal(attachmentsMatch([], null), true)
})

test('public visibility comes only from backend fields; submitting or approving alone is not public', () => {
  const base = { current_public_version_id: null, landlord_visibility: 'visible' as const, admin_blocked: false }
  assert.equal(isPubliclyVisible(base), false)
  assert.equal(visibilityLabel(base), 'Chưa hiển thị công khai')
  const live = { ...base, current_public_version_id: 'v' }
  assert.equal(visibilityLabel(live), 'Đang hiển thị công khai')
  assert.equal(visibilityLabel({ ...live, landlord_visibility: 'hidden' }), 'Đang ẩn')
  assert.equal(visibilityLabel({ ...live, admin_blocked: true }), 'Bị quản trị viên ẩn')
  assert.equal(isPubliclyVisible({ ...live, admin_blocked: true }), false)
})

test('status labels, tabs and counts', () => {
  assert.equal(statusLabel('withdrawn'), 'Đã rút')
  assert.equal(statusLabel('pending_review'), 'Chờ duyệt')
  assert.equal(matchesTab('all', 'withdrawn'), true)
  assert.equal(matchesTab('rejected', 'withdrawn'), false)
  assert.equal(matchesTab('draft', 'draft'), true)
  assert.deepEqual(countByStatus([{ latest_version_status: 'draft' }, { latest_version_status: 'draft' }, { latest_version_status: 'withdrawn' }, { latest_version_status: null }, { latest_version_status: 'rejected' }]),
    { draft: 2, pending_review: 0, approved: 0, rejected: 1 })
})

test('D12 error wording per status/code never leaks server text', () => {
  const err = (status: number, code: string, extra: Partial<ConstructorParameters<typeof ApiError>[0]> = {}) => new ApiError({ kind: 'http', status, code, ...extra })
  assert.match(describeLandlordError(err(403, 'FORBIDDEN')), /quyền Chủ trọ/)
  assert.equal(describeLandlordError(err(404, 'X')), 'Không tìm thấy tin đăng.')
  assert.match(describeLandlordError(err(409, 'INVALID_STATE')), /tải lại/)
  assert.equal(describeLandlordError(err(413, 'FILE_TOO_LARGE')), 'Ảnh vượt quá 5 MB.')
  assert.equal(describeLandlordError(err(415, 'UNSUPPORTED_MEDIA_TYPE')), 'Chỉ nhận ảnh JPEG hoặc PNG.')
  assert.match(describeLandlordError(err(422, 'VALIDATION_ERROR')), /chưa hợp lệ/)
  assert.equal(describeLandlordError(err(429, 'RATE_LIMIT_EXCEEDED', { retryAfterSeconds: 7 })), 'Máy chủ đang bận, thử lại sau 7 giây.')
  assert.match(describeLandlordError(err(429, 'RATE_LIMIT_EXCEEDED')), /ít phút/)
  assert.match(describeLandlordError(err(401, 'AUTHENTICATION_REQUIRED')), /hết hạn/)
  assert.match(describeLandlordError(err(503, 'FEATURE_NOT_ENABLED')), /chưa bật tính năng ảnh/)
  assert.match(describeLandlordError(err(503, 'DEPENDENCY_UNAVAILABLE')), /tạm thời/)
  assert.match(describeLandlordError(new ApiError({ kind: 'network', status: 0, code: 'NETWORK_ERROR' })), /Không kết nối/)
  assert.match(describeLandlordError(new ApiError({ kind: 'network', status: 0, code: 'REQUEST_TIMEOUT' })), /quá chậm/)
  assert.match(describeLandlordError(new ApiError({ kind: 'invalid_response', status: 200, code: 'INVALID_RESPONSE' })), /không hợp lệ/)
  assert.equal(describeLandlordError(new Error('SECRET path/x')), 'Đã xảy ra lỗi. Vui lòng thử lại sau.')
  assert.equal(isFeatureDisabled(err(503, 'FEATURE_NOT_ENABLED')), true)
  assert.equal(isFeatureDisabled(err(503, 'DEPENDENCY_UNAVAILABLE')), false)
})

test('upload failures: busy/auth/network/feature stop the queue; a bad file does not', () => {
  const http = (status: number, code = 'X') => new ApiError({ kind: 'http', status, code })
  assert.equal(uploadFailure(http(413)).stop, false)
  assert.equal(uploadFailure(http(415)).stop, false)
  assert.equal(uploadFailure(http(422)).stop, false)
  assert.equal(uploadFailure(http(429)).stop, true)
  assert.equal(uploadFailure(http(401)).stop, true)
  assert.equal(uploadFailure(new ApiError({ kind: 'network', status: 0, code: 'NETWORK_ERROR' })).stop, true)
  const disabled = uploadFailure(http(503, 'FEATURE_NOT_ENABLED'))
  assert.deepEqual([disabled.stop, disabled.featureDisabled], [true, true])
})

test('a new version carries the fields this form does not edit (district, ward, coordinates, date, alt text)', async () => {
  let body: Record<string, unknown> = {}
  const api = { createVersion: async (_id: string, b: Record<string, unknown>) => { body = b; return listing(ver()) } } as unknown as LandlordApi
  const M = '22222222-2222-4222-8222-222222222222'
  const old = ver({ status: 'rejected', district: 'Quận 1', ward: 'Phường 2', latitude: '10.776900', longitude: '106.700900', available_from: '2026-12-01',
    images: [{ id: 'i1', media_id: M, display_order: 0, alt_text: 'Cửa sổ' }] })
  await saveListing(api, listing(old), form, [{ media_id: M, display_order: 0, alt_text: null }])
  assert.equal(body.district, 'Quận 1')
  assert.equal(body.ward, 'Phường 2')
  assert.equal(body.latitude, '10.776900')
  assert.equal(body.longitude, '106.700900')
  assert.equal(body.available_from, '2026-12-01')
  assert.deepEqual(body.images, [{ media_id: M, display_order: 0, alt_text: 'Cửa sổ' }])
})

test('a new version sends no coordinates when the old one has none (they must come as a pair)', async () => {
  let body: Record<string, unknown> = {}
  const api = { createVersion: async (_id: string, b: Record<string, unknown>) => { body = b; return listing(ver()) } } as unknown as LandlordApi
  await saveListing(api, listing(ver({ status: 'approved' })), form, [])
  assert.equal('latitude' in body, false)
  assert.equal('longitude' in body, false)
})

test('attaching images to a draft keeps the alt text the version already has', async () => {
  let body: Record<string, unknown> = {}
  const api = { patchVersion: async (_l: string, _v: string, b: Record<string, unknown>) => { body = b; return listing(ver()) } } as unknown as LandlordApi
  const M = '22222222-2222-4222-8222-222222222222', N = '33333333-3333-4333-8333-333333333333'
  const draft = ver({ images: [{ id: 'i1', media_id: M, display_order: 0, alt_text: 'Cửa sổ' }] })
  await saveImages(api, listing(draft), [{ media_id: N, display_order: 0, alt_text: null }, { media_id: M, display_order: 1, alt_text: null }])
  assert.deepEqual(body.images, [{ media_id: N, display_order: 0, alt_text: null }, { media_id: M, display_order: 1, alt_text: 'Cửa sổ' }])
})

test('numbers typed with leading zeros are not reported as unsaved changes', () => {
  const saved: ListingFormValues = { ...form, rent: '7', deposit: '0', area: '25' }
  assert.equal(isDirty({ ...saved, rent: '007', deposit: '00', area: '025' }, saved), false)
  assert.equal(isDirty({ ...saved, area: '025.50' }, { ...saved, area: '25.5' }), false)
  assert.equal(isDirty({ ...saved, rent: '70' }, saved), true)
  assert.equal(toPatchBody({ ...saved, rent: '007', area: '025.50' }).area_m2, '25.5')
})

// availability has no form field (D2): only a brand-new listing gets the constant; an existing value is never overwritten.
test('availability: a new listing is created with "available"', async () => {
  let body: Record<string, unknown> = {}
  const api = { createListing: async (b: Record<string, unknown>) => { body = b; return listing(ver()) } } as unknown as LandlordApi
  await saveListing(api, null, form, [])
  assert.equal(body.availability, 'available')
})

test('availability: saving an existing draft does not send it, so a stored value other than "available" is kept', async () => {
  let body: Record<string, unknown> = {}
  const api = { patchVersion: async (_l: string, _v: string, b: Record<string, unknown>) => { body = b; return listing(ver()) } } as unknown as LandlordApi
  await saveListing(api, listing(ver({ availability: 'reserved' })), { ...form, title: 'Tên mới', rent: '9' }, [])
  assert.equal('availability' in body, false)
  assert.equal(body.title, 'Tên mới')
  assert.equal(body.rent_vnd, 9)
})

test('availability: a new version keeps the value of the previous version', async () => {
  let body: Record<string, unknown> = {}
  const api = { createVersion: async (_id: string, b: Record<string, unknown>) => { body = b; return listing(ver()) } } as unknown as LandlordApi
  await saveListing(api, listing(ver({ status: 'rejected', availability: 'reserved' })), form, [])
  assert.equal(body.availability, 'reserved')
  await saveListing(api, listing(ver({ status: 'approved' })), form, [])
  assert.equal(body.availability, 'available')
})

test('availability: submitting a changed draft saves without availability and then submits', async () => {
  const bodies: Record<string, unknown>[] = []
  const calls: string[] = []
  const api = {
    patchVersion: async (_l: string, _v: string, b: Record<string, unknown>) => { calls.push('patch'); bodies.push(b); return listing(ver({ availability: 'reserved' })) },
    submitVersion: async () => { calls.push('submit'); return listing(ver({ status: 'pending_review', availability: 'reserved' })) },
  } as unknown as LandlordApi
  const result = await submitListing(api, listing(ver({ availability: 'reserved' })), form, [], true, () => {})
  assert.deepEqual(calls, ['patch', 'submit'])
  assert.equal('availability' in bodies[0], false)
  assert.equal(result.versions[0].availability, 'reserved')
})

test('availability label: "Còn phòng" only for a new listing or a stored "available"; any other stored value is shown as it is', () => {
  assert.equal(availabilityLabel(undefined), 'Còn phòng')
  assert.equal(availabilityLabel('available'), 'Còn phòng')
  assert.equal(availabilityLabel('reserved'), 'reserved')
})
