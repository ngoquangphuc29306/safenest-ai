// What the real profile editor sends to `PATCH /api/v1/me` (pure). Backend rules (migration 0004, update_own_profile):
// sharing consent needs a phone, and changing the phone clears an earlier consent, so a kept consent is sent again with the new phone.
import { normalizePhone, type ProfilePatch } from '../../lib/api/accountApi.ts'

export interface ProfileEdit {
  fullName: string
  phone: string
  /** "Tenants who are signed in may see this phone on my published listings" (landlord accounts only). */
  sharePhone: boolean
}

/** Consent can only be given for a valid phone number. */
export function canSharePhone(phone: string): boolean {
  return phone.trim() !== '' && normalizePhone(phone) !== null
}

export function buildProfilePatch(saved: ProfileEdit, draft: ProfileEdit, landlord: boolean): ProfilePatch {
  const patch: ProfilePatch = {}
  const name = draft.fullName.trim()
  const phone = draft.phone.trim() ? normalizePhone(draft.phone) : null
  if (name !== saved.fullName) patch.full_name = name
  const phoneChanged = phone !== null && phone !== saved.phone
  if (phoneChanged) patch.phone = phone
  if (landlord) {
    const share = draft.sharePhone && canSharePhone(draft.phone)
    if (share !== saved.sharePhone || (share && phoneChanged)) patch.phone_sharing_consent = share
  }
  return patch
}
