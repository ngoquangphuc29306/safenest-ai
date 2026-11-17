// Pure rules of the real profile editor's PATCH /me body, including the landlord's phone-sharing consent.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildProfilePatch, canSharePhone, phoneClearBlocked } from '../../src/features/account/profilePatch.ts'

const saved = { fullName: 'Chủ Trọ', phone: '0901234567', sharePhone: false }

test('only changed name and phone are sent; nothing changed sends nothing', () => {
  assert.deepEqual(buildProfilePatch(saved, { ...saved }, true), {})
  assert.deepEqual(buildProfilePatch(saved, { ...saved, fullName: ' Tên Mới ' }, false), { full_name: 'Tên Mới' })
  assert.deepEqual(buildProfilePatch(saved, { ...saved, phone: '0909 888 777' }, false), { phone: '0909888777' })
  assert.deepEqual(buildProfilePatch(saved, { ...saved, phone: '' }, false), {}, 'an emptied phone is not sent (the backend has no way to remove it)')
})

test('consent is sent only by landlord accounts and only when it changes', () => {
  assert.deepEqual(buildProfilePatch(saved, { ...saved, sharePhone: true }, true), { phone_sharing_consent: true })
  assert.deepEqual(buildProfilePatch({ ...saved, sharePhone: true }, { ...saved, sharePhone: false }, true), { phone_sharing_consent: false })
  assert.deepEqual(buildProfilePatch(saved, { ...saved, sharePhone: true }, false), {}, 'a tenant-only account never sends consent')
})

test('a new phone never carries the consent given for the old number: no consent field is sent (the backend clears it)', () => {
  const sharing = { ...saved, sharePhone: true }
  assert.deepEqual(buildProfilePatch(sharing, { ...sharing, phone: '0909888777' }, true), { phone: '0909888777' })
  assert.deepEqual(buildProfilePatch(sharing, { ...sharing, phone: '0909888777', sharePhone: false }, true), { phone: '0909888777' })
  assert.deepEqual(buildProfilePatch(saved, { ...saved, phone: '0909888777', sharePhone: true }, true), { phone: '0909888777' }, 'ticking the box in the same save as a new number is not honoured: save the number first')
  assert.deepEqual(buildProfilePatch({ ...sharing, phone: '0909888777', sharePhone: false }, { ...sharing, phone: '0909888777', sharePhone: true }, true), { phone_sharing_consent: true }, 'once the number is saved, the landlord can opt in again')
})

test('consent needs a valid phone', () => {
  assert.equal(canSharePhone('0901234567'), true)
  assert.equal(canSharePhone(''), false)
  assert.equal(canSharePhone('abc'), false)
  assert.deepEqual(buildProfilePatch({ ...saved, phone: '' }, { fullName: saved.fullName, phone: '', sharePhone: true }, true), {}, 'no phone: consent is not sent')
})

test('a landlord cannot clear a saved phone (the backend cannot remove it), so consent is not revoked by a blank field', () => {
  const sharing = { ...saved, sharePhone: true }
  assert.equal(phoneClearBlocked(sharing, { ...sharing, phone: '' }, true), true)
  assert.equal(phoneClearBlocked(sharing, { ...sharing, phone: '  ' }, true), true)
  assert.equal(phoneClearBlocked(sharing, { ...sharing, phone: '' }, false), false, 'tenant-only accounts keep the old behaviour')
  assert.equal(phoneClearBlocked({ ...sharing, phone: '' }, { ...sharing, phone: '' }, true), false, 'no saved phone: nothing to clear')
  assert.equal(phoneClearBlocked(sharing, { ...sharing, phone: '0909888777' }, true), false)
})
