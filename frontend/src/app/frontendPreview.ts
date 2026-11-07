import type { Role } from './RoleSelection'

const previewRoleKey = 'safenest.frontend-preview.role'

// This flag only controls access to mock frontend screens. It grants no API permissions.
export const frontendPreviewEnabled = import.meta.env.DEV && import.meta.env.VITE_ENABLE_FRONTEND_PREVIEW === 'true'

export function getPreviewRole(): Role | null {
  if (!frontendPreviewEnabled) return null
  const value = window.sessionStorage.getItem(previewRoleKey)
  return value === 'tenant' || value === 'landlord' ? value : null
}

export function savePreviewRole(role: Role) {
  if (frontendPreviewEnabled) window.sessionStorage.setItem(previewRoleKey, role)
}

export function clearPreviewRole() {
  window.sessionStorage.removeItem(previewRoleKey)
}
