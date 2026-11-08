// Static checks over the frontend source: no secret keys, no second token store, no token decoding, no logging.
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'

const ROOT = new URL('../../', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')
const ALLOWED_VITE_VARIABLES = new Set(['VITE_API_BASE_URL', 'VITE_SUPABASE_URL', 'VITE_SUPABASE_ANON_KEY', 'VITE_ENABLE_FRONTEND_PREVIEW'])

function sourceFiles(directory: string): string[] {
  return readdirSync(directory).flatMap((name) => {
    const path = join(directory, name)
    if (statSync(path).isDirectory()) return sourceFiles(path)
    return /\.(ts|tsx)$/.test(name) ? [path] : []
  })
}

const files = sourceFiles(join(ROOT, 'src'))
const read = (path: string) => readFileSync(path, 'utf8')

test('the source files were found', () => assert.ok(files.length > 20))

test('no service-role / secret key or JWT literal is referenced in frontend source', () => {
  for (const file of files) {
    const text = read(file)
    assert.equal(/SERVICE_ROLE|service[_-]role/i.test(text.replace(/\/\/.*$/gm, '')), false, `${file}: service-role reference`)
    assert.equal(/sb_secret_[A-Za-z0-9]/.test(text), false, `${file}: secret key literal`)
    assert.equal(/eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}/.test(text), false, `${file}: JWT literal`)
    assert.equal(/process\.env/.test(text), false, `${file}: process.env`)
  }
})

test('only the documented public VITE_ variables are read, and .env.example lists exactly them', () => {
  const used = new Set<string>()
  for (const file of files) for (const match of read(file).matchAll(/\bVITE_[A-Z0-9_]+/g)) used.add(match[0])
  for (const name of used) assert.ok(ALLOWED_VITE_VARIABLES.has(name), `unexpected variable ${name}`)
  const example = new Set([...read(join(ROOT, '.env.example')).matchAll(/^(VITE_[A-Z0-9_]+)=/gm)].map((match) => match[1]))
  assert.deepEqual([...example].sort(), [...ALLOWED_VITE_VARIABLES].sort())
  assert.equal(/sb_secret_/.test(read(join(ROOT, '.env.example')).replace(/^#.*$/gm, '')), false)
})

test('src/lib has no custom token store, JWT decoding or console output', () => {
  for (const file of files.filter((path) => /[\\/]src[\\/]lib[\\/]/.test(path))) {
    const code = read(file).replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
    assert.equal(/localStorage|sessionStorage|document\.cookie|indexedDB/.test(code), false, `${file}: custom storage`)
    assert.equal(/\batob\(|Buffer\.from|jwt-decode|JSON\.parse\(\s*atob/.test(code), false, `${file}: token decoding`)
    assert.equal(/\bconsole\./.test(code), false, `${file}: console output`)
  }
})

test('the Authorization header is only ever built in the API client', () => {
  const code = (file: string) => read(file).replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '').replace(/\s\/\/.*$/gm, '')
  const offenders = files.filter((file) => /Authorization/.test(code(file)) && !/[\\/]lib[\\/]api[\\/]client\.ts$/.test(file))
  assert.deepEqual(offenders, [])
})
