// Auth session foundation on top of the Supabase browser client. No UI, no React context, no login/register handlers.
//
// What this is NOT: proof of authorization. `getSession()` only returns what the SDK holds in browser storage, and the
// access token is just a credential to send as a Bearer header. The backend verifies every token (and the user's roles)
// itself, and FastAPI stays the only source of truth for permissions. When a verified identity is needed, ask the backend
// (`GET /api/v1/me`) or call `supabase.auth.getUser()`; never decode the JWT here to grant anything.
//
// Nothing here logs: tokens and user data never reach the console.
//
// Note: relative imports in `src/lib` carry the `.ts` extension so `frontend/tests` can run them with `node --test`.
import type { AuthChangeEvent, Session } from '@supabase/supabase-js'
import { getSupabaseClient, getSupabaseConfigStatus, type SupabaseConfigResult } from './supabaseClient.ts'

/** Name/phone typed at registration (Supabase user metadata). Only used to fill an EMPTY backend profile; never an authority. */
export interface ProfileHints {
  fullName: string | null
  phone: string | null
}

/** `unconfigured` (public Supabase variables missing/invalid) is distinct from `signed_out` (configured, no session). */
export type AuthSnapshot =
  | { status: 'unconfigured'; missing: string[] }
  | { status: 'signed_out' }
  | { status: 'signed_in'; userId: string; email: string | null; profileHints: ProfileHints; expiresAt: number | null }

export type AuthEventKind = 'signed_in' | 'signed_out' | 'token_refreshed' | 'password_recovery' | 'initial' | 'other'

export interface AuthEvent {
  kind: AuthEventKind
  snapshot: AuthSnapshot
}

export type SignOutResult = { status: 'signed_out' } | { status: 'unconfigured' } | { status: 'failed' }

/** The part of the Supabase client this module uses; the real `SupabaseClient` satisfies it structurally. */
export interface AuthClientLike {
  auth: {
    getSession(): Promise<{ data: { session: Session | null }; error: unknown }>
    onAuthStateChange(callback: (event: AuthChangeEvent, session: Session | null) => void): {
      data: { subscription: { unsubscribe(): void } }
    }
    signOut(options?: { scope?: 'local' | 'global' | 'others' }): Promise<{ error: unknown }>
  }
}

/** The SDK could not read the stored session. Carries no token, user data or SDK message. */
export class AuthSessionError extends Error {
  readonly code = 'SESSION_READ_FAILED'
  constructor() {
    super('Không đọc được phiên đăng nhập.')
    this.name = 'AuthSessionError'
  }
}

export interface AuthSessionDeps {
  getClient: () => AuthClientLike | null
  getConfigStatus: () => SupabaseConfigResult
}

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim().length > 0 ? value.trim() : null
}

function snapshotOf(session: Session | null): AuthSnapshot {
  if (!session) return { status: 'signed_out' }
  const metadata: Record<string, unknown> = session.user.user_metadata ?? {}
  return {
    status: 'signed_in',
    userId: session.user.id,
    email: text(session.user.email),
    profileHints: { fullName: text(metadata.full_name), phone: text(metadata.phone) },
    expiresAt: session.expires_at ?? null,
  }
}

function kindOf(event: AuthChangeEvent): AuthEventKind {
  switch (event) {
    case 'SIGNED_IN': return 'signed_in'
    case 'SIGNED_OUT': return 'signed_out'
    case 'TOKEN_REFRESHED': return 'token_refreshed'
    case 'PASSWORD_RECOVERY': return 'password_recovery'
    case 'INITIAL_SESSION': return 'initial'
    default: return 'other'
  }
}

export function createAuthSession(deps: AuthSessionDeps) {
  function unconfigured(): AuthSnapshot | null {
    const status = deps.getConfigStatus()
    return status.configured ? null : { status: 'unconfigured', missing: status.missing }
  }

  async function readSession(): Promise<Session | null> {
    const client = deps.getClient()
    if (!client) return null
    let result: Awaited<ReturnType<AuthClientLike['auth']['getSession']>>
    try {
      result = await client.auth.getSession()
    } catch {
      throw new AuthSessionError()
    }
    if (result.error) throw new AuthSessionError()
    return result.data.session
  }

  /** Current auth state, read only when asked. Throws `AuthSessionError` if the stored session cannot be read. */
  async function getAuthSnapshot(): Promise<AuthSnapshot> {
    return unconfigured() ?? snapshotOf(await readSession())
  }

  /**
   * The SDK-managed access token (refreshed by the SDK when needed), or null when there is none. Null covers both
   * "signed out" and "not configured": call `getAuthSnapshot()` when the difference matters. Send it only as
   * `Authorization: Bearer` to the backend; never store, log or decode it.
   */
  async function getAccessToken(): Promise<string | null> {
    if (unconfigured()) return null
    return (await readSession())?.access_token ?? null
  }

  /**
   * Subscribes to sign-in, sign-out and token-refresh events and returns the unsubscribe function (call it on cleanup).
   * The listener runs in a separate task, never inside the SDK callback, so it may safely call Supabase APIs; no event
   * is delivered after unsubscribing. When the app is not configured nothing is subscribed.
   */
  function onAuthChange(listener: (event: AuthEvent) => void): () => void {
    const client = deps.getClient()
    if (!client) return () => {}
    let active = true
    const { data } = client.auth.onAuthStateChange((event, session) => {
      const next: AuthEvent = { kind: kindOf(event), snapshot: snapshotOf(session) }
      setTimeout(() => {
        if (active) listener(next)
      }, 0)
    })
    return () => {
      active = false
      data.subscription.unsubscribe()
    }
  }

  /** Signs out this browser only (`scope: 'local'`). Never throws and returns no SDK message. */
  async function signOut(): Promise<SignOutResult> {
    const client = deps.getClient()
    if (!client) return { status: 'unconfigured' }
    try {
      const { error } = await client.auth.signOut({ scope: 'local' })
      return error ? { status: 'failed' } : { status: 'signed_out' }
    } catch {
      return { status: 'failed' }
    }
  }

  return { getAuthSnapshot, getAccessToken, onAuthChange, signOut }
}

const session = createAuthSession({ getClient: getSupabaseClient, getConfigStatus: getSupabaseConfigStatus })

export const getAuthSnapshot = session.getAuthSnapshot
export const getAccessToken = session.getAccessToken
export const onAuthChange = session.onAuthChange
export const signOut = session.signOut
