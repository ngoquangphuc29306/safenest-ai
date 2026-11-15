// Task 23 browser check: POINTER input on page-row controls that sit just above the sticky bottom bar. Not part of `node --test`.
// Regression for b976a34: focusing on mousedown/touchstart must not scroll the list, or the click/tap lands elsewhere and the
// reorder/remove silently does nothing. Mouse: a real press (down, 100 ms, up at the same point); touch: locator.tap in a
// hasTouch + isMobile context. On b976a34 the mouse presses fail in Chromium (list scrolls 122 px); the emulated taps and WebKit
// (which does not focus a clicked button) do not reproduce it. DESKTOP ENGINE EMULATION ONLY: never evidence for a physical device.
// Every request is mocked in the browser (synthetic Supabase session); nothing reaches Supabase or the backend.
//   cd frontend && VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome   (or: playwright-cli close-all && playwright-cli open --browser=webkit)
//   playwright-cli run-code --filename=tests/browser/multi-page-pointer.check.js
// Returns JSON: { summaryLine, engine, results: { name: PASS | FAIL: why | N/A (why) } }.
async page => {
  const CONFIG = {
    app: 'http://localhost:5182',
    fixtureDir: 'E:/project/safenest-ai-mobile-iphone/frontend/tests/fixtures/pages/', // setInputFiles needs absolute paths
  }
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const browser = page.context().browser()
  const engine = `${browser?.browserType().name()} ${browser?.version()}`
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'tenant@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' }
  const files = ['orientation-1.jpg', 'tiny-300x200.jpg', 'transparent.png'].map((name) => CONFIG.fixtureDir + name)
  const results = {}, notes = {}

  for (const height of [600, 700]) {
    for (const input of ['mouse', 'touch']) {
      const touch = input === 'touch'
      const context = await browser.newContext({ viewport: { width: 390, height }, hasTouch: touch, isMobile: touch })
      await context.route(`${SB}/**`, (route) => route.request().method() === 'OPTIONS'
        ? route.fulfill({ status: 204, headers: cors })
        : route.fulfill({ status: 200, headers: cors, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) }))
      await context.route(`${API}/**`, (route) => route.request().method() === 'OPTIONS'
        ? route.fulfill({ status: 204, headers: cors })
        : route.fulfill({ status: 200, headers: cors, contentType: 'application/json', body: JSON.stringify({ user_id: user.id, full_name: 'Người thuê mẫu', phone: null, phone_sharing_consent_at: null, roles: ['tenant'] }) }))
      await context.addInitScript((value) => localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)), session)
      const p = await context.newPage()
      for (const [action, name] of [['up', 'Chuyển trang 2 lên trước'], ['remove', 'Xóa trang 2']]) {
        const key = `${input} 390x${height} ${name}`
        try {
          await p.goto(`${CONFIG.app}/ai-review`)
          await p.locator('.page-list').waitFor()
          await p.locator('.page-list__pick input[type=file]').setInputFiles(files)
          await p.waitForFunction(() => {
            const rows = [...document.querySelectorAll('.page-list__row')]
            return rows.length === 3 && rows.every((row) => row.querySelector('img.page-list__thumb')?.complete)
          }, null, { timeout: 30_000 })
          // Put the control just above the bar (fully visible, 4 px clear of it) by scrolling the review screen.
          const placed = await p.evaluate((label) => {
            const scroller = document.querySelector('.contract-review')
            const target = [...document.querySelectorAll('button')].find((b) => b.getAttribute('aria-label') === label)
            scroller.scrollTop += target.getBoundingClientRect().bottom - (document.querySelector('.contract-review__bottom').getBoundingClientRect().top - 4)
            const r = target.getBoundingClientRect(), barTop = document.querySelector('.contract-review__bottom').getBoundingClientRect().top
            return { gap: Math.round(barTop - r.bottom), visible: r.top >= scroller.getBoundingClientRect().top, scrollTop: scroller.scrollTop }
          }, name)
          if (placed.gap < 0 || placed.gap > 12 || !placed.visible) { results[key] = `N/A (could not place the control just above the bar: ${JSON.stringify(placed)})`; continue }
          const before = await p.evaluate(() => [...document.querySelectorAll('img.page-list__thumb')].map((img) => img.src))
          const control = p.getByRole('button', { name, exact: true })
          if (touch) await control.tap()
          else {
            // A real press: down, ~100 ms, up at the SAME screen point (locator.click sends both at once, which hides a scroll
            // that happens between them).
            const box = await control.boundingBox()
            await p.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
            await p.mouse.down()
            await p.waitForTimeout(100)
            await p.mouse.up()
          }
          const acted = await p.waitForFunction(([kind, srcs]) => {
            const now = [...document.querySelectorAll('img.page-list__thumb')].map((img) => img.src)
            return kind === 'remove' ? now.length === 2 : now[0] === srcs[1] && now[1] === srcs[0]
          }, [action, before], { timeout: 2000 }).then(() => true, () => false)
          const scrolled = await p.evaluate((top) => Math.round(document.querySelector('.contract-review').scrollTop - top), placed.scrollTop)
          notes[key] = { gap: placed.gap, scrolled }
          results[key] = acted ? 'PASS' :`FAIL: ${action} did not happen (gap ${placed.gap}px above the bar; the list scrolled ${scrolled}px)`
        } catch (error) {
          results[key] = `FAIL: ${String(error?.message ?? error).slice(0, 300)}`
        }
      }
      await context.close()
    }
  }
  const values = Object.values(results)
  const count = (prefix) => values.filter((v) => v.startsWith(prefix)).length
  return JSON.stringify({ check: 'multi-page-pointer', summaryLine: `${engine}: ${count('PASS')} PASS, ${count('FAIL')} FAIL, ${count('N/A')} N/A of ${values.length}`, engine, results, notes }, null, 1)
}
