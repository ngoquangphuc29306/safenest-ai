// Visibility table A1.1: label, hint and button come from one pure function.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { VersionStatus } from '../../src/lib/api/landlordApi.ts'
import { visibilityControl, type VisibilityInput } from '../../src/features/landlord/listingStatus.ts'

const make = (over: Partial<VisibilityInput>): VisibilityInput => ({
  admin_blocked: false, landlord_visibility: 'visible', current_public_version_id: null, latest_version_status: null, ...over,
})
const PUBLIC = 'v-1'

test('row 1: admin block disables the button', () => {
  assert.deepEqual(visibilityControl(make({ admin_blocked: true, landlord_visibility: 'hidden', latest_version_status: 'approved' })), {
    action: null, buttonLabel: null, statusLabel: 'Bị quản trị viên ẩn', hint: 'Tin bị quản trị viên tạm ẩn. Bạn không thể tự bật lại.',
  })
})
test('row 1 wins over visible + public', () => {
  const c = visibilityControl(make({ admin_blocked: true, current_public_version_id: PUBLIC, latest_version_status: 'approved' }))
  assert.equal(c.action, null); assert.equal(c.statusLabel, 'Bị quản trị viên ẩn')
})
test('row 2: hidden, no public version', () => {
  assert.deepEqual(visibilityControl(make({ landlord_visibility: 'hidden', latest_version_status: 'pending_review' })), {
    action: 'show', buttonLabel: 'Hiển thị tin', statusLabel: 'Đang ẩn', hint: 'Tin sẽ không hiển thị kể cả khi được duyệt.',
  })
})
test('row 3: visible, no public version', () => {
  assert.deepEqual(visibilityControl(make({ latest_version_status: 'draft' })), {
    action: 'hide', buttonLabel: 'Ẩn tin', statusLabel: 'Chưa hiển thị công khai', hint: 'Tin sẽ hiển thị ngay khi được duyệt.',
  })
})
test('row 4: hidden, approved public', () => {
  assert.deepEqual(visibilityControl(make({ landlord_visibility: 'hidden', current_public_version_id: PUBLIC, latest_version_status: 'approved' })), {
    action: 'show', buttonLabel: 'Hiển thị tin', statusLabel: 'Đang ẩn', hint: 'Tin đã được duyệt nhưng đang ẩn. Bấm "Hiển thị tin" để đăng công khai.',
  })
})
test('row 5: visible, approved public', () => {
  assert.deepEqual(visibilityControl(make({ current_public_version_id: PUBLIC, latest_version_status: 'approved' })), {
    action: 'hide', buttonLabel: 'Ẩn tin', statusLabel: 'Đang hiển thị công khai', hint: 'Người thuê đang thấy tin này.',
  })
})
test('row 6: visible, public, newer version not approved', () => {
  for (const s of ['pending_review', 'draft', 'rejected', 'withdrawn', null] as Array<VersionStatus | null>) {
    assert.deepEqual(visibilityControl(make({ current_public_version_id: PUBLIC, latest_version_status: s })), {
      action: 'hide', buttonLabel: 'Ẩn tin', statusLabel: 'Đang hiển thị công khai',
      hint: 'Người thuê đang thấy bản đã duyệt trước đó; thay đổi mới chỉ hiển thị sau khi được duyệt.',
    })
  }
})
test('row 7: hidden, public, newer version not approved', () => {
  for (const s of ['pending_review', 'draft', 'rejected'] as VersionStatus[]) {
    assert.deepEqual(visibilityControl(make({ landlord_visibility: 'hidden', current_public_version_id: PUBLIC, latest_version_status: s })), {
      action: 'show', buttonLabel: 'Hiển thị tin', statusLabel: 'Đang ẩn',
      hint: 'Tin đang ẩn. Bản đã duyệt trước đó sẽ hiển thị lại khi bạn bấm "Hiển thị tin".',
    })
  }
})
test('withdrawn behaves like draft', () => {
  for (const vis of ['visible', 'hidden'] as const) for (const pub of [null, PUBLIC]) {
    assert.deepEqual(visibilityControl(make({ landlord_visibility: vis, current_public_version_id: pub, latest_version_status: 'withdrawn' })),
      visibilityControl(make({ landlord_visibility: vis, current_public_version_id: pub, latest_version_status: 'draft' })))
  }
})
test('never claims public visibility without a public version', () => {
  for (const blocked of [true, false]) for (const vis of ['visible', 'hidden'] as const) for (const s of [null, 'draft', 'pending_review', 'approved', 'rejected', 'withdrawn'] as Array<VersionStatus | null>) {
    assert.notEqual(visibilityControl(make({ admin_blocked: blocked, landlord_visibility: vis, latest_version_status: s })).statusLabel, 'Đang hiển thị công khai')
  }
})
