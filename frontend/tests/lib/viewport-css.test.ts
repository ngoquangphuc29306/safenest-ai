// Static guards for edge-to-edge production screens on iOS Safari (no browser needed). Desktop Chromium treats svh/dvh/lvh alike, so the
// "toolbar collapsed but the app kept the small-viewport height" bug cannot be reproduced by size alone; these tests keep it out.
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { test } from 'node:test'

const root = new URL('../../', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')
const read = (path: string) => readFileSync(join(root, path), 'utf8')
function cssFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    return statSync(path).isDirectory() ? cssFiles(path) : path.endsWith('.css') ? [path] : []
  })
}
// Fixture-only preview screens (development preview, never shown in production) keep their own framed layout.
const PREVIEW_ONLY = /(HomePage|SearchPage|SearchResultsPage|SearchFilterSheet|RoomDetailPage)\.css$/

test('the viewport meta lets the page cover the whole screen (safe-area insets only exist with viewport-fit=cover)', () => {
  const html = read('index.html')
  assert.match(html, /<meta name="viewport"[^>]*viewport-fit=cover/)
  assert.match(html, /interactive-widget=resizes-content/) // the on-screen keyboard resizes the layout (Batch 1)
  assert.match(html, /<meta name="theme-color" content="#f8fafc"/) // the browser chrome matches the canvas, not white
})

test('screen heights use the dynamic viewport (dvh), never the small one (svh): a collapsing toolbar must not leave a band', () => {
  const tokens = read('src/styles/tokens.css')
  assert.match(tokens, /--sn-vh:\s*100vh/) // fallback for browsers without dvh
  assert.match(tokens, /@supports\s*\(height:\s*100dvh\)\s*\{\s*:root\s*\{\s*--sn-vh:\s*100dvh/)
  const offenders = cssFiles(join(root, 'src'))
    .filter((file) => !PREVIEW_ONLY.test(file))
    .filter((file) => /\d+[sl]vh/.test(readFileSync(file, 'utf8')))
    .map((file) => relative(root, file))
  assert.deepEqual(offenders, [], `production CSS still uses svh/lvh: ${offenders.join(', ')}`)
})

test('every full-screen shell takes its height from --sn-vh (not 100vh or 100%)', () => {
  const shells: Array<[string, RegExp]> = [
    ['src/App.css', /\.splash\s*\{[^}]*height:\s*var\(--sn-vh\)/],
    ['src/RoleSelection.css', /\.role-selection\s*\{[^}]*height:\s*var\(--sn-vh\)/],
    ['src/features/safe-room/safe-room.css', /\.safe-room\s*\{[^}]*height:\s*var\(--sn-vh\)/],
    ['src/features/contract-review/contract-review.css', /\.contract-review\s*\{[^}]*height:\s*var\(--sn-vh\)/],
    ['src/features/contract-review/workflow-screens.css', /\.review-flow-screen\s*\{[^}]*height:\s*var\(--sn-vh\)/],
  ]
  for (const [file, rule] of shells) assert.match(read(file), rule, `${file}: shell height must use var(--sn-vh)`)
})

test('the page behind the screens is the canvas colour, not white, and #root only centres its child on desktop', () => {
  const css = read('src/index.css')
  assert.match(css, /html\s*\{[^}]*background:\s*var\(--sn-color-canvas\)/)
  assert.match(css, /body\s*\{[^}]*background:\s*var\(--sn-color-canvas\)/)
  const phoneRule = css.split('@media (min-width: 600px)')[0]
  assert.doesNotMatch(phoneRule.slice(phoneRule.indexOf('#root {')), /place-items:\s*center/)
})
