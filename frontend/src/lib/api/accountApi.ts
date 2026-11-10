// Backend account endpoints (docs/api/API_CONTRACT.md, OpenAPI `Profile`, `ProfilePatch`, `RoleActivation`):
//   GET   /api/v1/me         -> Profile
//   PATCH /api/v1/me         -> Profile (only full_name, phone, phone_sharing_consent)
//   POST  /api/v1/me/roles   -> Profile (role: "tenant" | "landlord"; additive and idempotent, never "admin")
// The backend's `roles` list is the only authority: nothing here derives a role from the JWT or from local state.
//
// Note: relative imports in `src/lib` carry the `.ts` extension so `frontend/tests` can run them with `node --test`.
import { ApiError, api as defaultClient, type ApiClient } from './client.ts'

export type AppRole = 'tenant' | 'landlord' | 'admin'
export type SelfAssignableRole = 'tenant' | 'landlord'

export interface BackendProfile {
  user_id: string
  full_name: string | null
  phone: string | null
  phone_sharing_consent_at: string | null
  roles: AppRole[]
}

/** The only fields `PATCH /me` accepts. The backend rejects anything else. */
export interface ProfilePatch {
  full_name?: string
  phone?: string
  phone_sharing_consent?: boolean
}

const ROLES: readonly string[] = ['tenant', 'landlord', 'admin']

function invalidResponse(): ApiError {
  return new ApiError({ kind: 'invalid_response', status: 200, code: 'INVALID_RESPONSE' })
}

function nullableText(value: unknown): string | null | undefined {
  if (value === undefined || value === null) return null
  return typeof value === 'string' ? value : undefined
}

/** Validates the `Profile` DTO; anything unexpected is an invalid_response error, never a guessed default. */
export function parseProfile(data: unknown): BackendProfile {
  if (typeof data !== 'object' || data === null || Array.isArray(data)) throw invalidResponse()
  const record = data as Record<string, unknown>
  const fullName = nullableText(record.full_name)
  const phone = nullableText(record.phone)
  const consent = nullableText(record.phone_sharing_consent_at)
  const roles = record.roles
  if (typeof record.user_id !== 'string' || record.user_id.length === 0) throw invalidResponse()
  if (fullName === undefined || phone === undefined || consent === undefined) throw invalidResponse()
  if (!Array.isArray(roles) || !roles.every((role): role is AppRole => typeof role === 'string' && ROLES.includes(role))) throw invalidResponse()
  return { user_id: record.user_id, full_name: fullName, phone, phone_sharing_consent_at: consent, roles: [...new Set(roles)] }
}

/** Backend phone rule: optional "+", then 8-15 digits. Spaces, dots and dashes typed by the user are removed first. */
export function normalizePhone(value: string): string | null {
  const compact = value.replace(/[\s.-]/g, '')
  return /^\+?[0-9]{8,15}$/.test(compact) ? compact : null
}

export function createAccountApi(getToken: () => Promise<string | null>, client: ApiClient = defaultClient) {
  async function token(): Promise<string> {
    const value = await getToken()
    // No token means no request: the caller gets the same structured 401 the backend would have produced.
    if (!value) throw new ApiError({ kind: 'http', status: 401, code: 'AUTHENTICATION_REQUIRED' })
    return value
  }

  return {
    async getMe(signal?: AbortSignal): Promise<BackendProfile> {
      return parseProfile((await client.get('/api/v1/me', { token: await token(), signal })).data)
    },
    async patchMe(patch: ProfilePatch, signal?: AbortSignal): Promise<BackendProfile> {
      return parseProfile((await client.patch('/api/v1/me', { json: patch, token: await token(), signal })).data)
    },
    async activateRole(role: SelfAssignableRole, signal?: AbortSignal): Promise<BackendProfile> {
      return parseProfile((await client.post('/api/v1/me/roles', { json: { role }, token: await token(), signal })).data)
    },
  }
}

export type AccountApi = ReturnType<typeof createAccountApi>
