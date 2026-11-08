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
}

export type ProfileField = Exclude<keyof AccountProfile, 'avatarDataUrl' | 'role'>
