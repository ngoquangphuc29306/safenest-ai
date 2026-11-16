// Browser regression check for Task 8 (landlord dashboard, rooms, listing form on a phone). Not part of `node --test`.
// Real signed-in landlord: EVERY request mocked in the browser (synthetic session and /me); nothing reaches Supabase or the
// backend. Fixture data only on the dev preview server. Start both (placeholder public values, no real .env is read):
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   VITE_ENABLE_FRONTEND_PREVIEW=true npx vite --port 5179 --strictPort
//   playwright-cli open --browser=chrome && playwright-cli run-code --filename=tests/browser/landlord-mobile.check.js
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182', PREVIEW = globalThis.PREVIEW_URL || 'http://localhost:5179'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`landlord-mobile: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'chu.tro@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const json = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const apiCalls = []
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) }))
  await page.context().route(`${API}/**`, (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    apiCalls.push(`${req.method()} ${path}`)
    if (path === '/api/v1/me') return json(route, 200, { user_id: user.id, full_name: 'Trần Văn Chủ Trọ Có Tên Rất Dài Để Kiểm Tra Xuống Dòng', phone: null, phone_sharing_consent_at: null, roles: ['landlord'] })
    if (path === '/api/v1/landlord/listings') return json(route, 200, { items: [], limit: Number(new URL(req.url()).searchParams.get('limit')), offset: 0, has_more: false })
    return json(route, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
  })
  await page.goto(`${LIVE}/`)
  await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, session)

  const measure = () => page.evaluate(() => {
    const main = document.querySelector('main')
    const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden' }
    const controls = [...main.querySelectorAll('button, a[href], select, input:not([type=checkbox]):not([type=file]), textarea, label:has(input[type=checkbox])')].filter(visible)
    const small = controls.map((el) => ({ el, r: el.getBoundingClientRect() })).filter(({ r }) => r.width < 44 || r.height < 44)
      .map(({ el, r }) => `${(el.getAttribute('aria-label') || el.textContent || el.tagName).trim().slice(0, 24)} ${Math.round(r.width)}x${Math.round(r.height)}`)
    const texts = [...main.querySelectorAll('*')].filter((el) => visible(el) && [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))
    const tiny = texts.filter((el) => parseFloat(getComputedStyle(el).fontSize) < 12).map((el) => `${el.textContent.trim().slice(0, 22)} ${getComputedStyle(el).fontSize}`)
    const inputs = [...main.querySelectorAll('input:not([type=checkbox]):not([type=file]), select, textarea')].filter(visible)
    const smallInputs = inputs.filter((el) => parseFloat(getComputedStyle(el).fontSize) < 16).map((el) => el.getAttribute('placeholder') || el.tagName)
    const glyphs = controls.filter((el) => /[×✓←›]/.test(el.textContent)).map((el) => el.textContent.trim().slice(0, 20))
    return { overflow: document.documentElement.scrollWidth - innerWidth, width: main.getBoundingClientRect().width, small, tiny, smallInputs, glyphs }
  })
  const layoutOk = async (width, label) => {
    const m = await measure()
    expect(m.overflow <= 0, `${width}px ${label}: page scrolls sideways by ${m.overflow}px`)
    expect(m.width >= Math.min(width, 600) - 1, `${width}px ${label}: screen is ${m.width}px wide`)
    expect(m.small.length === 0, `${width}px ${label}: controls under 44px: ${m.small.join('; ')}`)
    expect(m.tiny.length === 0, `${width}px ${label}: text under 12px: ${m.tiny.join('; ')}`)
    expect(m.smallInputs.length === 0, `${width}px ${label}: inputs under 16px (iOS zooms): ${m.smallInputs.join('; ')}`)
    expect(m.glyphs.length === 0, `${width}px ${label}: glyphs used as icons: ${m.glyphs.join('; ')}`)
  }
  const text = () => page.locator('main').textContent()

  const results = []
  for (const width of [320, 360, 375, 390, 430]) {
    await page.setViewportSize({ width, height: 780 })

    // 1. Real landlord dashboard: no listing service is connected, so nothing may look like real counts, a verification state
    //    or an empty inbox; it says so and offers the form that does exist.
    await page.goto(`${LIVE}/landlord`)
    await page.getByRole('heading', { level: 1 }).first().waitFor()
    // The dashboard reads the (mocked) listing list first: wait until it has settled before reading the screen.
    await page.getByRole('button', { name: /Tạo tin đăng|Đăng tin/ }).first().waitFor({ timeout: 10000 })
    await layoutOk(width, 'dashboard (real)')
    const dashboard = await text()
    expect(!/\b00\b/.test(dashboard) && !dashboard.includes('Chưa xác minh') && !dashboard.includes('Bạn chưa có thông báo mới'),
      `${width}px: real dashboard shows invented counts/verification/inbox`)
    expect(!/chưa được kết nối/.test(dashboard), `${width}px: real dashboard still says listing management is not connected`)
    expect(await page.getByRole('button', { name: /Tạo tin đăng|Đăng tin/ }).first().count() === 1, `${width}px: no way to the listing form`)
    expect(await page.locator('[aria-current="page"]').count() === 1, `${width}px: landlord navigation has no current item`)
    // The toast's live region must already be in the page, empty, BEFORE the toast text arrives (a region that appears
    // together with its text is often not announced).
    expect(await page.locator('.landlord-dashboard__scroll [role=status]:empty').count() === 1, `${width}px: toast live region is not mounted before its text`)
    const bell = page.getByRole('button', { name: /thông báo/i }).first()
    await bell.click()
    const toast = page.getByRole('status').filter({ hasText: 'chưa được kết nối' }).last()
    await toast.waitFor()
    await layoutOk(width, 'dashboard toast')
    await page.getByRole('button', { name: 'Đóng thông báo' }).click()

    // 2. Real rooms: the same honesty; no status tabs that filter data that does not exist.
    await page.goto(`${LIVE}/landlord/rooms`)
    await page.getByRole('heading', { level: 1 }).first().waitFor()
    // The list is read from the (mocked) backend: wait for the request to settle instead of reading the loading text.
    await page.getByText('Bạn chưa có tin đăng nào').first().waitFor({ timeout: 10000 })
    await layoutOk(width, 'rooms (real)')
    const rooms = await text()
    expect(/Bạn chưa có tin đăng nào/.test(rooms) && !/chưa được kết nối/.test(rooms), `${width}px: real rooms screen does not show the empty state of the backend list`)

    // 3. Listing form: the action says what it does (checks the form on this device), errors are tied to their fields.
    await page.goto(`${LIVE}/landlord/create-listing`)
    await page.getByRole('heading', { level: 1 }).first().waitFor()
    await layoutOk(width, 'listing form')
    expect(await page.getByRole('button', { name: 'Gửi Admin duyệt' }).count() === 0, `${width}px: form promises sending to Admin`)
    await page.getByRole('button', { name: 'Lưu nháp' }).click()
    // The app moves focus in a timer after React marked the fields (WebKit reads earlier than that): wait for it, bounded.
    await page.waitForFunction(() => document.activeElement?.getAttribute('aria-invalid') === 'true', null, { timeout: 3000 }).catch(() => {})
    const invalid = await page.evaluate(() => [...document.querySelectorAll('[aria-invalid="true"]')].map((el) => {
      const ids = (el.getAttribute('aria-describedby') || '').split(' ').filter(Boolean)
      return { described: ids.some((id) => document.getElementById(id)?.textContent?.trim()), focused: el === document.activeElement }
    }))
    expect(invalid.length >= 4 && invalid.every((field) => field.described), `${width}px: invalid fields not described by their errors ${JSON.stringify(invalid)}`)
    expect(invalid[0].focused, `${width}px: focus did not move to the first invalid field`)
    await layoutOk(width, 'listing form errors')
    await page.getByLabel(/Tên tin đăng/).fill('Phòng trọ gần trường, có gác lửng và chỗ để xe máy rộng rãi cho sinh viên')
    await page.getByLabel(/Loại phòng/).selectOption('Phòng trọ')
    await page.getByLabel(/Diện tích/).fill('25')
    await page.getByLabel(/Giá thuê/).fill('2500000')
    // Nothing is saved here (the save/submit flow is covered by landlord-live.check.js): the form only holds unsaved changes.
    // Unsaved draft: leaving asks first, and staying keeps the draft.
    // window.confirm is stubbed in the page (answer: stay); playwright-cli keeps native dialogs for itself.
    await page.evaluate(() => { window.__asked = 0; window.confirm = () => { window.__asked += 1; return false } })
    await page.locator('nav').getByRole('button', { name: 'Trang chủ' }).click()
    expect(await page.evaluate(() => window.__asked) === 1, `${width}px: leaving a filled form did not ask first`)
    expect(await page.getByLabel(/Diện tích/).inputValue() === '25', `${width}px: draft lost after cancelling the leave`)
    // Leave through the app (answer: leave), so the form unmounts and its beforeunload guard goes with it.
    await page.evaluate(() => { window.confirm = () => true })
    await page.locator('nav').getByRole('button', { name: 'Trang chủ' }).click()
    await page.getByRole('heading', { level: 1, name: /Xin chào/ }).waitFor()

    // 4. Development preview: fixture listings keep their real-looking status labels and stay readable.
    // Cleared on the landlord route itself: on "/" the preview saves a tenant role asynchronously and could win the race.
    await page.goto(`${PREVIEW}/landlord`)
    await page.evaluate(() => { localStorage.clear(); sessionStorage.clear() })
    await page.reload()
    await page.locator('main').getByText(/Bản xem trước|xem trước/).first().waitFor()
    await layoutOk(width, 'dashboard (preview)')
    await page.goto(`${PREVIEW}/landlord/rooms`)
    await page.getByRole('heading', { level: 1 }).first().waitFor()
    await page.getByRole('button', { name: 'Chờ duyệt' }).click()
    await layoutOk(width, 'rooms (preview)')
    results.push({ width, ok: true })
  }

  // 5. 200% zoom (160-215 CSS px): nothing scrolls sideways on the real screens or the form.
  for (const width of [160, 195, 215]) {
    await page.setViewportSize({ width, height: 420 })
    for (const path of ['/landlord', '/landlord/rooms', '/landlord/create-listing']) {
      await page.goto(`${LIVE}/`)
      await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, session)
      await page.goto(`${LIVE}${path}`)
      await page.getByRole('heading', { level: 1 }).first().waitFor()
      const m = await measure()
      expect(m.overflow <= 0, `${width}px ${path}: page scrolls sideways by ${m.overflow}px`)
      // Nothing (the bottom navigation in particular) may cover the screen's own buttons once they are scrolled into view.
      const covered = await page.evaluate(() => [...document.querySelectorAll('main button:not(nav button)')].filter((button) => {
        if (!button.getBoundingClientRect().height) return false
        button.scrollIntoView({ block: 'nearest' })
        const r = button.getBoundingClientRect()
        const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
        return !(hit && button.contains(hit))
      }).map((button) => button.textContent.trim().slice(0, 24)))
      expect(covered.length === 0, `${width}px ${path}: buttons covered by other content: ${covered.join('; ')}`)
    }
    results.push({ width, zoom: '200%' })
  }
  return results
}
