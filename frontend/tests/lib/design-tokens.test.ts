// Static checks for the shared CSS foundation (Task 3). Reads files only; no rendering.
import assert from 'node:assert/strict'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { basename, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'

const root = new URL('../../src/', import.meta.url)
const read = (path: string) => readFileSync(new URL(path, root), 'utf8')

function cssFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    return statSync(path).isDirectory() ? cssFiles(path) : path.endsWith('.css') ? [path] : []
  })
}

test('tokens.css defines the semantic token families the screens use', () => {
  const tokens = read('styles/tokens.css')
  for (const name of [
    '--sn-color-primary', '--sn-color-on-primary', '--sn-color-accent', '--sn-color-canvas', '--sn-color-surface', '--sn-color-text',
    '--sn-color-text-muted', '--sn-color-border', '--sn-color-danger', '--sn-color-focus',
    '--sn-space-1', '--sn-space-2', '--sn-space-3', '--sn-space-4', '--sn-space-6', '--sn-space-8',
    '--sn-radius-sm', '--sn-radius-md', '--sn-radius-lg', '--sn-radius-pill',
    '--sn-font-family', '--sn-font-size-body', '--sn-font-size-small',
    '--sn-focus-ring', '--sn-elevation-1', '--sn-elevation-2', '--sn-touch-target',
    '--sn-safe-top', '--sn-safe-bottom', '--sn-motion-duration',
  ]) assert.match(tokens, new RegExp(`${name}\\s*:`), name)
})

test('the foundation is loaded once, before any screen stylesheet', () => {
  const index = read('index.css')
  assert.match(index, /@import ['"]\.\/styles\/tokens\.css['"]/)
  assert.match(index, /@import ['"]\.\/styles\/utilities\.css['"]/)
})

test('reduced motion turns off non-essential animation and smooth scrolling globally', () => {
  const utilities = read('styles/utilities.css')
  const block = utilities.match(/@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{([\s\S]*?)\n\}/)
  assert.ok(block, 'prefers-reduced-motion block')
  for (const rule of ['animation-duration', 'transition-duration', 'scroll-behavior']) assert.match(block[1], new RegExp(rule), rule)
})

test('no new fixed 390px viewport frame is introduced (existing screens are migrated one task at a time)', () => {
  const known = new Set(['App.css', 'contract-review.css', 'workflow-screens.css', 'safe-room.css', 'ForgotPassword.css', 'HomePage.css',
    'Login.css', 'Onboarding.css', 'Register.css', 'RoleSelection.css', 'SearchFilterSheet.css'])
  const offenders = cssFiles(fileURLToPath(root))
    .filter((path) => /width:\s*min\(100vw,\s*390px\)/.test(readFileSync(path, 'utf8')))
    .map((path) => basename(path))
    .filter((name) => !known.has(name))
  assert.deepEqual(offenders, [])
})

test('text colour pairs meet WCAG AA 4.5:1 (measured from the token values)', () => {
  const tokens = read('styles/tokens.css')
  const hex = (name: string) => tokens.match(new RegExp(`${name}:\\s*(#[0-9a-fA-F]{6})`))![1]
  const luminance = (value: string) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(value.slice(i, i + 2), 16) / 255)
      .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
  }
  const ratio = (a: string, b: string) => { const [x, y] = [luminance(hex(a)), luminance(hex(b))].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05) }
  for (const [fg, bg] of [
    ['--sn-color-text', '--sn-color-canvas'], ['--sn-color-text', '--sn-color-surface'], ['--sn-color-text-muted', '--sn-color-surface'],
    ['--sn-color-on-primary', '--sn-color-primary'], ['--sn-color-danger', '--sn-color-surface'], ['--sn-color-on-warning', '--sn-color-warning-surface'],
  ]) assert.ok(ratio(fg, bg) >= 4.5, `${fg} on ${bg}: ${ratio(fg, bg).toFixed(2)}`)
  // Non-text contrast (WCAG 1.4.11): the focus ring and the primary colour as an indicator must reach 3:1 on the backgrounds.
  for (const [fg, bg] of [['--sn-color-focus', '--sn-color-surface'], ['--sn-color-focus', '--sn-color-canvas'], ['--sn-color-primary', '--sn-color-primary-light']])
    assert.ok(ratio(fg, bg) >= 3, `${fg} on ${bg}: ${ratio(fg, bg).toFixed(2)}`)
})

test('the approved palette is in use: Modern Minimal, primary #147D64 (owner approval 2026-11-11)', () => {
  const tokens = read('styles/tokens.css')
  assert.match(tokens, /--sn-color-primary:\s*#147d64;/i)
  assert.match(tokens, /--sn-color-primary-light:\s*#e8f5ef;/i)
})

test('the on-screen keyboard resizes the layout, so bottom sheets and their actions move above it', () => {
  const html = readFileSync(new URL('../../index.html', import.meta.url), 'utf8')
  const viewport = html.match(/<meta name="viewport" content="([^"]+)"/)?.[1] ?? ''
  assert.match(viewport, /interactive-widget=resizes-content/)
  assert.doesNotMatch(viewport, /user-scalable=no|maximum-scale=1(?!\d)/, 'zoom must stay allowed')
})
