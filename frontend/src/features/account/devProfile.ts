import type { AccountProfile } from './types'

/** Illustrative profile data. Loaded only by the development preview. */
export function createDevProfile(): AccountProfile {
  return {
    fullName: 'Nguyễn Minh Đức',
    phone: '0987 654 321',
    email: 'duc.nguyen@email.com',
    schoolOrArea: 'Đại học Bách Khoa Đà Nẵng / Liên Chiểu',
    dateOfBirth: '2003-08-15',
    gender: 'male',
    avatarDataUrl: null,
    role: 'tenant',
  }
}
