// Browser check for the slow/failed account load after sign-in (H0 hotfix). NOT iPhone or production evidence: it only shows that
// the loading screen, the automatic GET /me retry and the manual retry behave in desktop engines. Run it in Chromium AND WebKit.
// Every Supabase Auth and API request is mocked in the browser (page routes); no real service is reached. Takes ~1 min: the
// 8 s / 20 s thresholds and the 1.5 s / 3 s retry delays are waited for in real time.
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome   (or --browser=webkit)
//   playwright-cli run-code --filename=tests/browser/auth-account-loading.check.js
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`auth-account-loading: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000bb', aud: 'authenticated', role: 'authenticated', email: 'cham@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z', identities: [{ id: 'x' }] }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const json = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const profile = { user_id: user.id, full_name: 'Người dùng', phone: null, phone_sharing_consent_at: null, roles: ['tenant'] }
  // `plan` is consumed one entry per GET /me: 'ok' | 'abort' | 'hold' (waits for release(), then aborts) | a number (http status).
  let plan = [], meCalls = 0, release = () => {}
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => {
    const req = route.request(), url = req.url()
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (url.includes('/logout')) return route.fulfill({ status: 204, headers: cors })
    return json(route, 200, url.includes('/user') ? user : session)
  })
  await page.context().route(`${API}/**`, async (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (path !== '/api/v1/me') return json(route, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
    meCalls += 1
    const step = plan.length ? plan.shift() : 'ok'
    if (step === 'hold') { await new Promise((resolve) => { release = resolve }); return route.abort('failed').catch(() => {}) }
    if (step === 'abort') return route.abort('failed').catch(() => {})
    if (typeof step === 'number') return json(route, step, { error: { code: step === 401 ? 'UNAUTHORIZED' : 'SERVICE_UNAVAILABLE', message: 'x' } })
    return json(route, 200, profile)
  })
  const label = () => page.evaluate(() => document.querySelector('main')?.getAttribute('aria-label') ?? '')
  const bodyText = () => page.evaluate(() => document.body.innerText)
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  const waitLabel = (re, timeout = 8000) => page.waitForFunction((source) => new RegExp(source).test(document.querySelector('main')?.getAttribute('aria-label') ?? ''), re.source, { timeout })
  const reset = async (plans, stored = true) => {
    plan = [] // the first load may still read a session stored by the previous scenario and ask for /me: that must not use this plan
    await page.goto(`${LIVE}/`)
    await page.evaluate((s) => { localStorage.clear(); if (s) localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(s)) }, stored ? session : null)
    await page.goto('about:blank') // anything still in flight from the previous scenario ends before this one starts
    await page.waitForTimeout(300)
    plan = plans; meCalls = 0
  }
  const results = []
  await page.setViewportSize({ width: 390, height: 740 })

  // 1. Real login form -> /me held (slow cold start) -> loading screen (not the brand splash) -> hint at 8 s -> escape at 20 s
  //    -> the held request fails with a network error -> automatic retry succeeds with no tap -> signed-in screen.
  await reset(['hold'], false)
  await page.goto(`${LIVE}/`)
  await page.getByRole('button', { name: /Đăng nhập/ }).first().click()
  await page.locator('#login-username').fill('cham@example.invalid')
  await page.locator('#login-password').fill('mat-khau-gia')
  await page.locator('form').getByRole('button', { name: 'Đăng nhập' }).click()
  await waitLabel(/Đang tải tài khoản/)
  const t0 = Date.now()
  expect(await label() !== 'SafeNest AI', 'the brand splash is shown while the account loads')
  let text = await bodyText()
  expect(/Đang tải tài khoản/.test(text), 'loading text missing')
  expect(!/khởi động/.test(text) && !/Đăng xuất/.test(text), 'the slow-start hint or sign-out appeared immediately')
  expect(await page.locator('[role=status]').count() === 1, 'loading state is not announced as role=status')
  expect(await overflow() <= 0, '390px loading screen scrolls sideways')
  await page.waitForTimeout(Math.max(0, 8500 - (Date.now() - t0)))
  text = await bodyText()
  expect(/Máy chủ đang phản hồi chậm/.test(text) && !/khởi động/.test(text), 'slow-start hint missing (or claims a cold start) after 8 s')
  expect(!/Đăng xuất/.test(text), 'sign-out appeared before 20 s')
  expect(await overflow() <= 0, '390px slow hint scrolls sideways')
  await page.setViewportSize({ width: 320, height: 640 })
  expect(await overflow() <= 0, '320px slow hint scrolls sideways')
  await page.waitForTimeout(Math.max(0, 20500 - (Date.now() - t0)))
  expect(await page.getByRole('button', { name: 'Đăng xuất' }).isVisible(), 'sign-out button missing after 20 s')
  expect(await overflow() <= 0, '320px with the sign-out button scrolls sideways')
  await page.setViewportSize({ width: 390, height: 740 })
  expect(meCalls === 1, `expected 1 GET /me while held, saw ${meCalls}`)
  release() // the held request now fails with a network error
  await waitLabel(/^(?!Đang tải tài khoản|SafeNest AI)/, 10000)
  await page.waitForTimeout(300)
  expect(!/Không tải được tài khoản/.test(await bodyText()), 'the error screen showed although the automatic retry should succeed')
  expect(meCalls === 2, `expected 2 GET /me (1 failed + 1 automatic retry), saw ${meCalls}`)
  expect(await label() !== 'Lỗi tải tài khoản SafeNest' && !/Đăng nhập SafeNest|Giới thiệu SafeNest/.test(await label()), `did not reach the signed-in screen: "${await label()}"`)
  results.push('login-slow-hint-escape-auto-retry ok')

  // 2. Three transient failures (network, 503, 503): error screen with the new text; one tap on "Thử lại" enters the app.
  await reset(['abort', 503, 503])
  await page.goto(`${LIVE}/`)
  await waitLabel(/Lỗi tải tài khoản/, 15000)
  expect(meCalls === 3, `expected 3 attempts before the error, saw ${meCalls}`)
  text = await bodyText()
  expect(/Máy chủ tạm thời không khả dụng\. Vui lòng thử lại sau ít phút\./.test(text) && !/kết nối/.test(text), 'error text missing (503 must not be called a lost connection)')
  expect(await overflow() <= 0, '390px error screen scrolls sideways')
  await page.setViewportSize({ width: 320, height: 640 })
  expect(await overflow() <= 0, '320px error screen scrolls sideways')
  await page.setViewportSize({ width: 390, height: 740 })
  await page.getByRole('button', { name: 'Thử lại' }).click()
  await waitLabel(/^(?!Đang tải tài khoản|Lỗi tải tài khoản)/, 8000)
  expect(meCalls === 4, `expected 4 GET /me after the manual retry, saw ${meCalls}`)
  results.push('three-failures-error-manual-retry ok')

  // 3. 401 on /me: the session is dropped at once (no retry) and the user is back on a signed-out screen.
  await reset([401])
  await page.goto(`${LIVE}/`)
  await page.getByRole('button', { name: /Đăng nhập/ }).first().waitFor({ timeout: 8000 })
  await page.waitForTimeout(2000) // longer than the first retry delay: a wrongly retried 401 would show up as a second call
  expect(meCalls === 1, `a 401 must not be retried, saw ${meCalls} calls`)
  results.push('401-signed-out-no-retry ok')

  // 4. The escape button signs out while the account is still loading.
  await reset(['hold'])
  await page.goto(`${LIVE}/`)
  await waitLabel(/Đang tải tài khoản/)
  await page.getByRole('button', { name: 'Đăng xuất' }).waitFor({ timeout: 22000 })
  await page.getByRole('button', { name: 'Đăng xuất' }).click()
  await page.getByRole('button', { name: /Đăng nhập/ }).first().waitFor({ timeout: 8000 })
  release()
  await page.waitForTimeout(2500) // the aborted chain must not make another call or bring the account back
  expect(meCalls === 1, `sign-out must cancel the retry chain, saw ${meCalls} calls`)
  results.push('escape-sign-out ok')
  return results
}
