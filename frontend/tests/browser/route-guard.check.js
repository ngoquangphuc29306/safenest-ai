// Browser regression check for route guards, role boundaries and preview isolation in PRODUCTION mode (preview off).
// Every Supabase/API request is mocked in the browser; no real service is reached. Same server as the other live checks:
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome && playwright-cli run-code --filename=tests/browser/route-guard.check.js
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`route-guard: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const EMAIL = 'rieng.tu.rat.dai@example.invalid', NAME = 'Tên Riêng Tư Của Người Dùng'
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: EMAIL, user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const json = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const mock = { roles: [], me: 'ok' }
  const apiCalls = []
  await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (route.request().url().includes('/logout')) return route.fulfill({ status: 204, headers: cors })
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) })
  })
  await page.context().route(`${API}/**`, (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    apiCalls.push(`${req.method()} ${path}`)
    if (path === '/api/v1/me') return mock.me === 'error' ? json(route, 503, { error: { code: 'SERVICE_UNAVAILABLE', message: 'x' } }) : json(route, 200, { user_id: user.id, full_name: NAME, phone: '0901234567', phone_sharing_consent_at: null, roles: mock.roles })
    if (path === '/api/v1/rooms') return json(route, 200, { items: [], has_more: false })
    if (path === '/api/v1/contracts') return json(route, 200, { items: [], has_more: false })
    return json(route, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
  })
  // The first load may still read a stored session (left by another check) and request the profile: clear it, leave the page and let
  // anything in flight finish BEFORE the calls are counted.
  const signedOut = async () => { await page.goto(`${LIVE}/`); await page.evaluate(() => localStorage.clear()); await page.goto('about:blank'); await page.waitForTimeout(600) }
  const signedIn = async () => { await page.goto(`${LIVE}/`); await page.evaluate((s) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(s)) }, session) }
  // Lands on a path and reports where the app ended up (path + the screen's own label), after the guard has settled.
  const landing = async (path) => {
    await page.goto(`${LIVE}${path}`)
    await page.waitForFunction(() => document.querySelector('main[aria-label]') && !document.querySelector('.splash'), null, { timeout: 8000 }).catch(() => {})
    await page.waitForTimeout(500)
    return { path: new URL(page.url()).pathname, screen: await page.evaluate(() => document.querySelector('main')?.getAttribute('aria-label') ?? '') }
  }
  const PUBLIC = /Giới thiệu SafeNest|Đăng nhập SafeNest|^SafeNest AI$/ // the splash is public too (it moves on to onboarding after ~2 s)
  const results = []

  // 1. Signed out: every protected and every preview-only path ends at the public entry; no private text, no API call.
  await signedOut()
  const callsBefore = apiCalls.length // the first page load may still have read a stored session; count only what follows
  for (const path of ['/account', '/landlord', '/landlord/rooms', '/landlord/create-listing', '/contracts', '/ai-review', '/safe-room', '/home', '/search', '/search/results', '/rooms/abc']) {
    const at = await landing(path)
    expect(PUBLIC.test(at.screen), `signed out ${path}: ended on "${at.screen}" (${at.path})`)
    expect(!(await page.locator('body').textContent()).includes(NAME), `signed out ${path}: private name visible`)
  }
  expect(apiCalls.slice(callsBefore).filter((c) => c.startsWith('GET /api/v1/me')).length === 0, `signed out: profile requested without a session (${apiCalls.slice(callsBefore).join(', ')})`)
  results.push('signed-out ok')

  // 2. Tenant only: landlord screens and preview-only routes land on SafeRoom; the landlord API surface is never shown.
  mock.roles = ['tenant']
  await signedIn()
  for (const path of ['/', '/landlord', '/landlord/rooms', '/landlord/create-listing', '/search', '/search/results']) {
    const at = await landing(path)
    expect(at.screen === 'SafeRoom' && at.path === '/safe-room', `tenant ${path}: ended on "${at.screen}" ${at.path} (expected SafeRoom)`)
  }
  // MS-2: /home and /rooms/<id> are real tenant screens now (API data), never the preview fixtures.
  const home = await landing('/home')
  expect(home.screen === 'Trang chủ' && home.path === '/home', `tenant /home: ended on "${home.screen}" ${home.path}`)
  const room = await landing('/rooms/abc')
  const roomText = await page.locator('body').textContent()
  expect(room.screen === 'Chi tiết phòng' && roomText.includes('Phòng không còn được đăng công khai'), `tenant /rooms/abc: ended on "${room.screen}" ${room.path}`)
  expect(!/Dữ liệu minh họa|\(mẫu\)|Phòng mẫu này|Phòng trọ nổi bật/.test(roomText + (await (await landing('/home'), page.locator('body').textContent()))), 'tenant: preview fixture wording is visible')
  expect(!apiCalls.some((call) => call.includes('/rooms/abc')), 'a malformed room id reached the API')
  results.push('tenant ok')

  // 3. Landlord only: tenant screens land on the landlord home.
  mock.roles = ['landlord']
  await signedIn()
  for (const path of ['/safe-room', '/ai-review', '/contracts', '/home', '/rooms/abc']) {
    const at = await landing(path)
    expect(at.path === '/landlord' && /Chủ trọ/.test(at.screen), `landlord ${path}: ended on "${at.screen}" ${at.path} (expected the landlord home)`)
  }
  results.push('landlord ok')

  // 4. Dual role: both shells are reachable, and the address bar matches the screen.
  mock.roles = ['tenant', 'landlord']
  await signedIn()
  const t = await landing('/safe-room'), l = await landing('/landlord')
  expect(t.screen === 'SafeRoom' && l.path === '/landlord', `dual role: ${JSON.stringify({ t, l })}`)
  results.push('dual ok')

  // 5. No role yet: role selection, nothing else.
  mock.roles = []
  await signedIn()
  for (const path of ['/safe-room', '/landlord', '/account']) {
    const at = await landing(path)
    expect(/Chọn vai trò/.test(at.screen), `no role ${path}: ended on "${at.screen}"`)
  }
  results.push('no-role ok')

  // 6. Account service down: an honest error with retry; no shell, no data.
  mock.roles = ['tenant']; mock.me = 'error'
  await signedIn()
  const down = await landing('/safe-room')
  // A 503 is retried automatically (1.5 s + 3 s) before the error screen appears: wait for it instead of reading the loading screen.
  await page.getByRole('button', { name: /Thử lại/ }).waitFor({ timeout: 10000 }).catch(() => {})
  down.screen = await page.evaluate(() => document.querySelector('main')?.getAttribute('aria-label') ?? '')
  expect(/Lỗi tải tài khoản/.test(down.screen) && await page.getByRole('button', { name: /Thử lại/ }).count() === 1, `account down: "${down.screen}"`)
  mock.me = 'ok'
  results.push('account-error ok')

  // 7. Sign out ends the session; the Back button cannot show the protected screen or private data again.
  await signedIn()
  await landing('/account')
  await page.getByRole('button', { name: 'Đăng xuất tài khoản' }).click()
  await page.waitForFunction(() => !localStorage.getItem('sb-sbmock-auth-token'), null, { timeout: 5000 })
  await page.goBack().catch(() => {})
  await page.waitForTimeout(800)
  const afterBack = await page.evaluate(() => ({ screen: document.querySelector('main')?.getAttribute('aria-label') ?? '', text: document.body.textContent, path: location.pathname }))
  expect(PUBLIC.test(afterBack.screen) && !afterBack.text.includes(NAME) && !afterBack.text.includes(EMAIL), `after sign-out + Back: "${afterBack.screen}" ${afterBack.path}`)
  expect(await page.evaluate(() => Object.keys(localStorage).filter((k) => /auth|token|session/i.test(k)).length) === 0, 'session keys remain in storage after sign-out')
  results.push('sign-out ok')

  // 8. Production build mode: preview data and controls are not rendered anywhere on the public/auth screens.
  await signedOut()
  await page.goto(`${LIVE}/`)
  const publicText = await page.locator('body').textContent()
  expect(!/DEV PREVIEW|Dữ liệu minh họa|\(mẫu\)/.test(publicText), 'preview wording is visible in production mode')
  results.push('no-preview-leak ok')
  return results
}
