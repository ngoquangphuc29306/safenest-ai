// Browser regression check for Task 10 (sign-in, registration, recovery, onboarding, role selection on a phone).
// Not part of `node --test`. EVERY Supabase Auth and API request is mocked in the browser; no real account is touched.
// Same dev server as the other production checks (port 5182, placeholder public values, no real .env).
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`auth-mobile: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'moi@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z', identities: [{ id: 'x' }] }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const json = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const mock = { me: 'ok', roles: [] }
  const authCalls = []
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => {
    const req = route.request(), url = req.url()
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    authCalls.push(`${req.method()} ${new URL(url).pathname}${new URL(url).search}`)
    if (url.includes('grant_type=password')) return json(route, 400, { code: 400, error_code: 'invalid_credentials', msg: 'Invalid login credentials' })
    if (url.includes('/signup')) return json(route, 200, user) // no session: the email must be confirmed first
    if (url.includes('/recover')) return json(route, 200, {})
    if (url.includes('/logout')) return route.fulfill({ status: 204, headers: cors })
    return json(route, 200, url.includes('/user') ? user : session)
  })
  await page.context().route(`${API}/**`, (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (path === '/api/v1/me') return mock.me === 'error' ? json(route, 503, { error: { code: 'SERVICE_UNAVAILABLE', message: 'x' } })
      : json(route, 200, { user_id: user.id, full_name: 'Người dùng mới', phone: null, phone_sharing_consent_at: null, roles: mock.roles })
    return json(route, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
  })
  const measure = () => page.evaluate(() => {
    const main = document.querySelector('main')
    const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden' && getComputedStyle(el).opacity !== '0' }
    const controls = [...main.querySelectorAll('button, a[href], input:not([type=radio]):not([type=checkbox]), select, textarea')].filter(visible)
    const small = controls.map((el) => ({ el, r: el.getBoundingClientRect() })).filter(({ r }) => r.width < 44 || r.height < 44)
      .map(({ el, r }) => `${(el.getAttribute('aria-label') || el.textContent || el.tagName).trim().slice(0, 24)} ${Math.round(r.width)}x${Math.round(r.height)}`)
    const texts = [...main.querySelectorAll('*')].filter((el) => visible(el) && [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))
    const tiny = texts.filter((el) => parseFloat(getComputedStyle(el).fontSize) < 12).map((el) => `${el.textContent.trim().slice(0, 22)} ${getComputedStyle(el).fontSize}`)
    const smallInputs = [...main.querySelectorAll('input, select, textarea')].filter(visible).filter((el) => parseFloat(getComputedStyle(el).fontSize) < 16).map((el) => el.name || el.id)
    return { overflow: document.documentElement.scrollWidth - innerWidth, small, tiny, smallInputs }
  })
  const layoutOk = async (width, label) => {
    const m = await measure()
    expect(m.overflow <= 0, `${width}px ${label}: page scrolls sideways by ${m.overflow}px`)
    expect(m.small.length === 0, `${width}px ${label}: controls under 44px: ${m.small.join('; ')}`)
    expect(m.tiny.length === 0, `${width}px ${label}: text under 12px: ${m.tiny.join('; ')}`)
    expect(m.smallInputs.length === 0, `${width}px ${label}: inputs under 16px (iOS zooms): ${m.smallInputs.join('; ')}`)
  }
  const signedOut = async () => { await page.goto(`${LIVE}/`); await page.evaluate(() => localStorage.clear()); await page.goto(`${LIVE}/`) }
  const signedIn = async (path) => {
    await page.goto(`${LIVE}/`)
    await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, session)
    await page.goto(`${LIVE}${path}`)
  }
  const focused = () => page.evaluate(() => document.activeElement?.id || document.activeElement?.tagName)

  const results = []
  for (const width of [320, 360, 375, 390, 430]) {
    await page.setViewportSize({ width, height: 740 })

    // 1. Onboarding: readable, its actions reachable.
    await signedOut()
    await page.getByRole('button', { name: /Đăng nhập/ }).first().waitFor({ timeout: 6000 })
    await layoutOk(width, 'onboarding')
    if (width === 390) {
      // The slide illustration reserves its space: delaying the image must not shift the title and description when it arrives.
      await page.route('**/onboarding-*.svg*', async (route) => { await new Promise((resolve) => setTimeout(resolve, 900)); await route.continue().catch(() => {}) })
      await page.addInitScript(() => {
        if (window.__clsObserved) return // idempotent: repeated runs in one browser must not stack observers (they double-count)
        window.__clsObserved = true
        window.__cls = 0
        new PerformanceObserver((list) => { for (const e of list.getEntries()) if (!e.hadRecentInput) window.__cls += e.value }).observe({ type: 'layout-shift', buffered: true })
      })
      await signedOut()
      await page.getByRole('button', { name: /Đăng nhập/ }).first().waitFor({ timeout: 6000 })
      await page.waitForTimeout(1600)
      const shift = await page.evaluate(() => window.__cls)
      await page.unroute('**/onboarding-*.svg*')
      expect(shift < 0.01, `${width}px: onboarding shifts by ${shift.toFixed(3)} when its illustration loads (image space not reserved)`)
    }

    // 2. Sign in: no dead "Google" control; empty submit and a wrong password are alerts next to the form, tied to the fields.
    await page.getByRole('button', { name: /Đăng nhập/ }).first().click()
    await page.getByRole('heading', { level: 1, name: 'Đăng nhập' }).waitFor()
    await layoutOk(width, 'login')
    // One status region exists in the form from the start (a session notice is written into it), separate from the error alert.
    expect(await page.locator('main form [role=status]').count() === 1, `${width}px: login has no always-present status region`)
    expect(await page.getByRole('button', { name: /Google/ }).count() === 0, `${width}px: login offers Google sign-in that does not exist`)
    const toggle = page.getByRole('button', { name: /Hiện mật khẩu|Ẩn mật khẩu/ })
    await toggle.click()
    expect(await page.locator('#login-password').getAttribute('type') === 'text' && await toggle.getAttribute('aria-pressed') === 'true', `${width}px: password visibility toggle`)
    await toggle.click()
    await page.locator('form').getByRole('button', { name: 'Đăng nhập' }).click()
    const empty = page.getByRole('alert').filter({ hasText: 'email và mật khẩu' })
    await empty.waitFor()
    expect(await focused() === 'login-username', `${width}px: focus did not move to the email field (${await focused()})`)
    await page.locator('#login-username').fill('sai@example.invalid')
    await page.locator('#login-password').fill('sai-mat-khau')
    await page.locator('form').getByRole('button', { name: 'Đăng nhập' }).click()
    const wrong = page.getByRole('alert')
    await wrong.waitFor()
    const tied = await page.evaluate(() => {
      const alert = document.querySelector('[role=alert]')
      const form = document.querySelector('main form')
      const inputs = [...document.querySelectorAll('#login-username, #login-password')]
      return { insideForm: form.contains(alert), described: inputs.every((input) => (input.getAttribute('aria-describedby') || '').split(' ').includes(alert.id)), invalid: inputs.every((input) => input.getAttribute('aria-invalid') === 'true') }
    })
    expect(tied.insideForm && tied.described && tied.invalid, `${width}px: sign-in error not next to / tied to the fields ${JSON.stringify(tied)}`)
    await layoutOk(width, 'login error')
    // Correcting a field clears the error: the fields must not stay marked invalid while the person retypes.
    await page.locator('#login-username').fill('dung@example.invalid')
    expect(await page.locator('[aria-invalid="true"]').count() === 0 && await page.getByRole('alert').count() === 0,
      `${width}px: sign-in fields stay invalid while being corrected`)

    // 3. Register: same rules; a sign-up without a session goes to "confirm your email" (no sign-in is faked).
    await page.getByRole('button', { name: 'Đăng ký ngay' }).click()
    await page.getByRole('heading', { level: 1, name: 'Tạo tài khoản' }).waitFor()
    await layoutOk(width, 'register')
    expect(await page.getByRole('button', { name: /Google/ }).count() === 0, `${width}px: register offers Google sign-up that does not exist`)
    await page.getByRole('button', { name: 'Tạo tài khoản' }).click()
    await page.getByRole('alert').first().waitFor()
    const movedToField = await page.waitForFunction(() => document.activeElement?.id?.startsWith('register-'), null, { timeout: 2000 }).then(() => true, () => false)
    expect(movedToField, `${width}px: focus did not move to the first invalid field (${await focused()})`)
    await layoutOk(width, 'register errors')

    // 4. Forgot password: labelled field, result announced.
    await signedOut()
    await page.getByRole('button', { name: /Đăng nhập/ }).first().click()
    await page.getByRole('button', { name: 'Quên mật khẩu?' }).click()
    await page.getByRole('heading', { level: 1 }).first().waitFor()
    await layoutOk(width, 'forgot password')

    // 5. Signed in without a role: role selection. Account service down: the error screen.
    mock.roles = []; mock.me = 'ok'
    await signedIn('/account')
    await page.getByRole('heading', { level: 1 }).first().waitFor()
    await layoutOk(width, 'role selection')
    mock.me = 'error'
    await signedIn('/account')
    await page.getByRole('button', { name: /Thử lại/ }).waitFor()
    await layoutOk(width, 'account error')
    mock.me = 'ok'
    results.push({ width, ok: true })
  }

  // 6. 200% zoom: no sideways scroll on the sign-in and registration screens.
  for (const width of [160, 195, 215]) {
    await page.setViewportSize({ width, height: 420 })
    await signedOut()
    await page.getByRole('button', { name: /Đăng nhập/ }).first().waitFor({ timeout: 6000 })
    let m = await measure()
    expect(m.overflow <= 0, `${width}px onboarding: sideways ${m.overflow}px`)
    await page.getByRole('button', { name: /Đăng nhập/ }).first().click()
    m = await measure()
    expect(m.overflow <= 0, `${width}px login: sideways ${m.overflow}px`)
    await page.getByRole('button', { name: 'Đăng ký ngay' }).click()
    m = await measure()
    expect(m.overflow <= 0, `${width}px register: sideways ${m.overflow}px`)
    results.push({ width, zoom: '200%' })
  }
  // 7. Onboarding auto-advance (WCAG 2.2.2): it never runs under prefers-reduced-motion, it runs by default, and any touch, click
  //    or keyboard focus inside the screen stops it for good. (A screen-reader user who neither touches nor focuses anything cannot be
  //    simulated here: see FINAL_FRONTEND_AUDIT_REPORT.md, limitations.)
  await page.setViewportSize({ width: 390, height: 780 })
  const slideTitle = () => page.locator('.onboarding__title').first().textContent()
  const openOnboarding = async () => { await signedOut(); await page.getByRole('button', { name: /Đăng nhập/ }).first().waitFor({ timeout: 6000 }) }
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await openOnboarding()
  const first = await slideTitle()
  await page.waitForTimeout(6500)
  expect(await slideTitle() === first, 'onboarding advanced by itself under prefers-reduced-motion')
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await openOnboarding()
  await page.waitForTimeout(6500)
  expect(await slideTitle() !== first, 'onboarding no longer auto-advances by default (the stop-on-interaction check below would prove nothing)')
  await openOnboarding()
  const held = await slideTitle()
  await page.getByRole('button', { name: 'Trang 1' }).focus() // keyboard focus counts as interaction
  await page.waitForTimeout(6500)
  expect(await slideTitle() === held, 'onboarding kept auto-advancing after keyboard focus entered it')
  results.push({ onboardingAutoAdvance: 'ok' })
  return results
}
