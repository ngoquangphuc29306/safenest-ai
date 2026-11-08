// Supabase browser client for SafeNest Auth. Only PUBLIC configuration is read here (`VITE_SUPABASE_URL` and the public
// anon/publishable key `VITE_SUPABASE_ANON_KEY`); a service-role or secret key must never reach the browser bundle.
//
// Session storage: the SDK's standard browser persistence is used (localStorage, `persistSession` + `autoRefreshToken`).
// There is deliberately no second token store. Anything in browser storage is readable by JavaScript, so preventing XSS
// (no raw HTML rendering, strict handling of untrusted text) stays essential; cookies/SSR are out of scope.
//
// Nothing runs at import time: the client is created on first use, and creating it performs no network request.
//
// Note: relative imports in `src/lib` carry the `.ts` extension so `frontend/tests` can run them with `node --test`.
import { createClient, type SupabaseClient } from '@supabase/supabase-js'

export interface SupabaseConfig {
  url: string
  anonKey: string
}

export type SupabaseConfigResult =
  | { configured: true; config: SupabaseConfig }
  | { configured: false; missing: string[] }

const URL_VARIABLE = 'VITE_SUPABASE_URL'
const KEY_VARIABLE = 'VITE_SUPABASE_ANON_KEY'

/** Pure: validates the public variables without creating anything. Never echoes a value (a bad key may be a secret). */
export function readSupabaseConfig(env: Record<string, unknown>): SupabaseConfigResult {
  const missing: string[] = []
  const rawUrl = typeof env[URL_VARIABLE] === 'string' ? env[URL_VARIABLE].trim() : ''
  const rawKey = typeof env[KEY_VARIABLE] === 'string' ? env[KEY_VARIABLE].trim() : ''

  let url = ''
  try {
    const parsed = new URL(rawUrl)
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:') url = parsed.origin
  } catch {
    // reported below as missing/invalid
  }
  if (!url) missing.push(URL_VARIABLE)
  // A secret key in a VITE_ variable would be shipped to every visitor: refuse it instead of using it.
  if (!rawKey || rawKey.startsWith('sb_secret_')) missing.push(KEY_VARIABLE)

  return missing.length > 0 ? { configured: false, missing } : { configured: true, config: { url, anonKey: rawKey } }
}

/** Builds a client without any network I/O. Exposed so tests and future code can inject their own configuration. */
export function createSupabaseClient(config: SupabaseConfig): SupabaseClient {
  return createClient(config.url, config.anonKey, {
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true },
  })
}

/** Lazy single-instance holder. The env reader and the factory are injectable so the behaviour can be tested. */
export function createSupabaseProvider(
  readEnv: () => Record<string, unknown>,
  factory: (config: SupabaseConfig) => SupabaseClient = createSupabaseClient,
) {
  let status: SupabaseConfigResult | null = null
  let instance: SupabaseClient | null = null
  return {
    /** Configuration status (the env is read once). */
    getStatus(): SupabaseConfigResult {
      status ??= readSupabaseConfig(readEnv())
      return status
    },
    /** The single client, or null when the public configuration is absent or invalid (the app keeps working). */
    getClient(): SupabaseClient | null {
      const current = this.getStatus()
      if (!current.configured) return null
      instance ??= factory(current.config)
      return instance
    },
  }
}

const provider = createSupabaseProvider(() => import.meta.env ?? {})

export const getSupabaseConfigStatus = (): SupabaseConfigResult => provider.getStatus()
export const getSupabaseClient = (): SupabaseClient | null => provider.getClient()
