export type AccountRole = 'tenant' | 'landlord'
export type ProfileGender = 'male' | 'female' | 'other'

export interface AccountProfile {
  fullName: string
  phone: string
  email: string
  schoolOrArea: string
  dateOfBirth: string
  gender: ProfileGender
  avatarDataUrl: string | null
  role: AccountRole
  /** Real accounts only: the landlord agreed that signed-in tenants may see the phone on published listings. */
  sharePhone?: boolean
}

export type ProfileField = Exclude<keyof AccountProfile, 'avatarDataUrl' | 'role' | 'sharePhone'>
