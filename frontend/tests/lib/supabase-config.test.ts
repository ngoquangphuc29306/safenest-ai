import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { SupabaseClient } from '@supabase/supabase-js'
import {
  createSupabaseClient,
  createSupabaseProvider,
  getSupabaseClient,
  getSupabaseConfigStatus,
  readSupabaseConfig,
} from '../../src/lib/auth/supabaseClient.ts'

const GOOD = { VITE_SUPABASE_URL: 'http://127.0.0.1:54321/', VITE_SUPABASE_ANON_KEY: 'public-anon-key-for-test' }

test('missing configuration is reported by name, not thrown', () => {
  assert.deepEqual(readSupabaseConfig({}), { configured: false, missing: ['VITE_SUPABASE_URL', 'VITE_SUPABASE_ANON_KEY'] })
  assert.deepEqual(readSupabaseConfig({ VITE_SUPABASE_URL: GOOD.VITE_SUPABASE_URL }), { configured: false, missing: ['VITE_SUPABASE_ANON_KEY'] })
  assert.deepEqual(readSupabaseConfig({ VITE_SUPABASE_ANON_KEY: 'k' }), { configured: false, missing: ['VITE_SUPABASE_URL'] })
  assert.deepEqual(readSupabaseConfig({ VITE_SUPABASE_URL: '   ', VITE_SUPABASE_ANON_KEY: '' }).configured, false)
})

test('public configuration is consumed correctly (origin only, trimmed)', () => {
  const result = readSupabaseConfig({ VITE_SUPABASE_URL: '  https://abc.supabase.co/some/path ', VITE_SUPABASE_ANON_KEY: ' key ' })
  assert.deepEqual(result, { configured: true, config: { url: 'https://abc.supabase.co', anonKey: 'key' } })
  assert.equal(readSupabaseConfig(GOOD).configured, true)
})

test('invalid URLs (not http/https) are rejected', () => {
  for (const url of ['ftp://x.example', 'javascript:alert(1)', 'not a url']) {
    assert.deepEqual(readSupabaseConfig({ VITE_SUPABASE_URL: url, VITE_SUPABASE_ANON_KEY: 'k' }), { configured: false, missing: ['VITE_SUPABASE_URL'] })
  }
})

test('a secret key in the public variable is refused and never echoed', () => {
  const result = readSupabaseConfig({ VITE_SUPABASE_URL: GOOD.VITE_SUPABASE_URL, VITE_SUPABASE_ANON_KEY: 'sb_secret_abcdef123456' })
  assert.deepEqual(result, { configured: false, missing: ['VITE_SUPABASE_ANON_KEY'] })
  assert.equal(JSON.stringify(result).includes('abcdef123456'), false)
})

test('the app-level accessors do not crash without configuration (Node has no Vite env)', () => {
  assert.equal(getSupabaseConfigStatus().configured, false)
  assert.equal(getSupabaseClient(), null)
})

test('the provider creates ONE client lazily and none when unconfigured', () => {
  let created = 0
  const factory = () => { created += 1; return {} as SupabaseClient }
  const unconfigured = createSupabaseProvider(() => ({}), factory)
  assert.equal(unconfigured.getClient(), null)
  assert.equal(created, 0)

  const provider = createSupabaseProvider(() => GOOD, factory)
  assert.equal(created, 0, 'nothing is created until the client is requested')
  const first = provider.getClient()
  assert.equal(provider.getClient(), first)
  assert.equal(created, 1)
})

test('creating a real client performs no network request', async () => {
  const original = globalThis.fetch
  let requests = 0
  globalThis.fetch = (async () => { requests += 1; return new Response('{}') }) as typeof fetch
  try {
    const client = createSupabaseClient({ url: 'http://127.0.0.1:54321', anonKey: 'public-anon-key-for-test' })
    assert.ok(client.auth)
    await new Promise((resolve) => setTimeout(resolve, 50))
    assert.equal(requests, 0)
    await client.auth.stopAutoRefresh()
  } finally {
    globalThis.fetch = original
  }
})
