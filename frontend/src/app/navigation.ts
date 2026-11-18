// Screen model and session-aware navigation guard. Pure (no React, no `import.meta.env`) so it is tested in Node.
//
// The guard is UX only: it decides which screen to SHOW for a requested screen. Authorization is enforced by the backend
// (JWT + roles) on every API call; hiding a screen here never grants or protects anything by itself.
//
// Note: relative imports carry the `.ts` extension so `frontend/tests` can run this file with `node --test`.
import type { AppRole } from '../lib/api/accountApi.ts'

export type Screen =
  | 'splash' | 'onboarding' | 'login' | 'register' | 'role-selection' | 'forgot-password' | 'confirm-email' | 'reset-password'
  | 'home' | 'search' | 'search-results' | 'room-detail'
  | 'safe-room' | 'ai-review' | 'contracts' | 'account'
  | 'landlord-home' | 'landlord-rooms' | 'landlord-create-listing'
  | 'admin-moderation'

export type ResolvedScreen = Screen | 'session-loading' | 'account-error'
export type ShellRole = 'tenant' | 'landlord'

/** Deep-link paths. Only the signed-in shell and the (fixture based) development preview screens have URLs. */
export const screenPaths: Record<string, Screen> = {
  '/home': 'home',
  '/search': 'search',
  '/search/results': 'search-results',
  '/safe-room': 'safe-room',
  '/ai-review': 'ai-review',
  '/contracts': 'contracts',
  '/account': 'account',
  '/landlord': 'landlord-home',
  '/landlord/rooms': 'landlord-rooms',
  '/landlord/create-listing': 'landlord-create-listing',
  '/admin/moderation': 'admin-moderation',
}
export const pathByScreen = Object.fromEntries(Object.entries(screenPaths).map(([path, screen]) => [screen, path])) as Partial<Record<Screen, string>>

export const isRoomPath = (path: string) => /^\/rooms\/[^/]+$/.test(path)

/** The screen a URL asks for, in every build mode; the guard decides whether it may be shown. */
export function screenForPath(path: string): Screen | null {
  if (isRoomPath(path)) return 'room-detail'
  return Object.hasOwn(screenPaths, path) ? screenPaths[path] : null
}

const PUBLIC_AUTH = new Set<Screen>(['onboarding', 'login', 'register', 'forgot-password', 'confirm-email', 'reset-password'])
/** The fixture search flow exists only in the development preview. */
const PREVIEW_ONLY = new Set<Screen>(['search', 'search-results'])
/** `home` and `room-detail` show real data to a signed-in tenant (their fixture versions belong to the signed-out preview only). */
const TENANT_SHELL = new Set<Screen>(['home', 'safe-room', 'ai-review', 'contracts', 'room-detail'])
const LANDLORD_SHELL = new Set<Screen>(['landlord-home', 'landlord-rooms', 'landlord-create-listing'])

export type GuardAccount =
  | { status: 'loading' }
  | { status: 'error' }
  | { status: 'ready'; roles: readonly AppRole[] }
  | null

export interface GuardInput {
  requested: Screen
  status: 'loading' | 'unconfigured' | 'signed_out' | 'signed_in'
  recovery: boolean
  account: GuardAccount
  /** The role view the user picked this session among the roles the backend gave them (UI preference, not authority). */
  preferredRole: ShellRole | null
  /** `import.meta.env.DEV && VITE_ENABLE_FRONTEND_PREVIEW === 'true'`. */
  previewEnabled: boolean
}

/** The role view to show: the preferred one if the backend gave it to the user, else tenant, else landlord. */
export function activeRoleOf(roles: readonly AppRole[], preferred: ShellRole | null): ShellRole | null {
  if (preferred && roles.includes(preferred)) return preferred
  if (roles.includes('tenant')) return 'tenant'
  if (roles.includes('landlord')) return 'landlord'
  return null
}

export function landingFor(roles: readonly AppRole[], preferred: ShellRole | null): Screen {
  return activeRoleOf(roles, preferred) === 'landlord' ? 'landlord-home' : 'safe-room'
}

/** An admin account with no tenant/landlord role has no other shell, so it always lands on moderation. */
export const isAdminOnly = (roles: readonly AppRole[]) => roles.includes('admin') && !roles.includes('tenant') && !roles.includes('landlord')

export interface Resolved {
  screen: ResolvedScreen
  /** The URL path that matches `screen`; null when the URL must be left alone. */
  path: string | null
}

function withPath(screen: ResolvedScreen): Resolved {
  if (screen === 'session-loading' || screen === 'account-error' || screen === 'splash' || screen === 'room-detail') return { screen, path: null }
  return { screen, path: pathByScreen[screen] ?? '/' }
}

export function resolveScreen(input: GuardInput): Resolved {
  const { requested, status, account, previewEnabled } = input

  if (input.recovery && status === 'signed_in') return withPath('reset-password')
  if (requested === 'splash') return withPath('splash')

  if (status === 'loading') {
    // The session is still being restored: public screens can show, everything else waits instead of flashing.
    return withPath(PUBLIC_AUTH.has(requested) && requested !== 'reset-password' ? requested : 'session-loading')
  }

  if (status !== 'signed_in') {
    // Signed out or not configured. Production never shows a signed-in screen; the development preview may, and only then.
    if (requested === 'reset-password') return withPath('login')
    if (PUBLIC_AUTH.has(requested)) return withPath(requested)
    return withPath(previewEnabled && requested !== 'admin-moderation' ? requested : 'onboarding') // no fixture admin screen
  }

  // Signed in. The preview is off for real sessions, so fixture screens are unreachable.
  if (account === null || account.status === 'loading') return withPath('session-loading')
  if (account.status === 'error') return withPath('account-error')

  const roles = account.roles
  if (isAdminOnly(roles)) return withPath('admin-moderation')
  const active = activeRoleOf(roles, input.preferredRole)
  if (requested === 'admin-moderation') return withPath(roles.includes('admin') ? 'admin-moderation' : active === null ? 'role-selection' : landingFor(roles, input.preferredRole))
  if (active === null) return withPath('role-selection') // an account without tenant/landlord role must choose one first

  const landing = landingFor(roles, input.preferredRole)
  if (PUBLIC_AUTH.has(requested) || requested === 'role-selection' || PREVIEW_ONLY.has(requested)) return withPath(landing)
  if (LANDLORD_SHELL.has(requested)) return withPath(roles.includes('landlord') ? requested : landing)
  if (TENANT_SHELL.has(requested)) return withPath(roles.includes('tenant') ? requested : landing)
  return withPath(requested) // account
}
