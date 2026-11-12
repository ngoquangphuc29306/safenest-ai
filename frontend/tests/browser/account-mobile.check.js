// Browser regression check for Task 9 (account and profile on a phone). Not part of `node --test`: it needs a browser.
// Real signed-in account with EVERY request mocked in the browser (synthetic Supabase session, /me, PATCH /me, sign-out);
// nothing reaches Supabase or the backend. Same dev server as landlord-mobile.check.js (port 5182).
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`account-mobile: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'nguoi.dung.co.dia.chi.email.rat.dai@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const json = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const mock = { roles: ['tenant', 'landlord'], name: 'Nguyễn Thị Minh Anh Phương Thảo Có Tên Rất Dài', phone: '0901234567', patch: 'ok' }
  const patches = []
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (route.request().url().includes('/logout')) return route.fulfill({ status: 204, headers: cors })
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) })
  })
  const profile = () => ({ user_id: user.id, full_name: mock.name, phone: mock.phone, phone_sharing_consent_at: null, roles: mock.roles })
  await page.context().route(`${API}/**`, (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (path === '/api/v1/me' && req.method() === 'PATCH') {
      patches.push(req.postDataJSON())
      if (mock.patch === 'error') return json(route, 503, { error: { code: 'SERVICE_UNAVAILABLE', message: 'x' } })
      if (patches.at(-1).full_name) mock.name = patches.at(-1).full_name
      return json(route, 200, profile())
    }
    if (path === '/api/v1/me') return json(route, 200, profile())
    if (path === '/api/v1/rooms') return json(route, 200, { items: [], has_more: false })
    return json(route, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
  })
  const signIn = async () => {
    await page.goto(`${LIVE}/`)
    await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, session)
  }
  const openAccount = async () => { await page.goto(`${LIVE}/account`); await page.getByRole('heading', { level: 1 }).first().waitFor() }
  const measure = () => page.evaluate(() => {
    const main = document.querySelector('main')
    const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden' }
    const controls = [...main.querySelectorAll('button, a[href], input, select, textarea')].filter(visible)
    const small = controls.map((el) => ({ el, r: el.getBoundingClientRect() })).filter(({ r }) => r.width < 44 || r.height < 44)
      .map(({ el, r }) => `${(el.getAttribute('aria-label') || el.textContent || el.tagName).trim().slice(0, 24)} ${Math.round(r.width)}x${Math.round(r.height)}`)
    const texts = [...main.querySelectorAll('*')].filter((el) => visible(el) && [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))
    const tiny = texts.filter((el) => parseFloat(getComputedStyle(el).fontSize) < 12).map((el) => `${el.textContent.trim().slice(0, 22)} ${getComputedStyle(el).fontSize}`)
    const smallInputs = [...main.querySelectorAll('input, select, textarea')].filter(visible).filter((el) => parseFloat(getComputedStyle(el).fontSize) < 16).map((el) => el.name || el.id)
    const glyphs = controls.filter((el) => /[×✓♂♀⚥›]/.test(el.textContent)).map((el) => el.textContent.trim().slice(0, 20))
    return { overflow: document.documentElement.scrollWidth - innerWidth, width: main.getBoundingClientRect().width, small, tiny, smallInputs, glyphs }
  })
  const layoutOk = async (width, label) => {
    const m = await measure()
    expect(m.overflow <= 0, `${width}px ${label}: page scrolls sideways by ${m.overflow}px`)
    expect(m.width >= Math.min(width, 600) - 1, `${width}px ${label}: screen is ${m.width}px wide`)
    expect(m.small.length === 0, `${width}px ${label}: controls under 44px: ${m.small.join('; ')}`)
    expect(m.tiny.length === 0, `${width}px ${label}: text under 12px: ${m.tiny.join('; ')}`)
    expect(m.smallInputs.length === 0, `${width}px ${label}: inputs under 16px: ${m.smallInputs.join('; ')}`)
    expect(m.glyphs.length === 0, `${width}px ${label}: glyphs used as icons: ${m.glyphs.join('; ')}`)
  }
  const activeText = () => page.evaluate(() => (document.activeElement?.getAttribute('aria-label') || document.activeElement?.textContent || document.activeElement?.tagName || '').trim())

  const results = []
  for (const width of [320, 360, 375, 390, 430]) {
    await page.setViewportSize({ width, height: 780 })
    mock.roles = ['tenant', 'landlord']; mock.name = 'Nguyễn Thị Minh Anh Phương Thảo Có Tên Rất Dài'; mock.patch = 'ok'
    await signIn()
    await openAccount()

    // 1. Profile: no invented verification state; unavailable settings are not buttons that do nothing.
    await layoutOk(width, 'account')
    const account = await page.locator('main').textContent()
    expect(!account.includes('Chưa xác minh danh tính'), `${width}px: real account shows an invented verification state`)
    expect(account.includes(user.email), `${width}px: email is cut or missing`)
    for (const name of ['Đổi mật khẩu', 'Cài đặt ứng dụng'])
      expect(await page.getByRole('button', { name: new RegExp(name) }).count() === 0, `${width}px: "${name}" is a button that does nothing`)
    expect((account.match(/Chưa khả dụng/g) || []).length >= 2, `${width}px: unavailable settings are not labelled`)

    // 1b. The selected "Tài khoản" tab keeps its filled icon (screen-level svg rules must not reach the shared navigation).
    const activeIconFill = () => page.evaluate(() => {
      const shape = document.querySelector('nav [aria-current="page"] svg circle, nav .is-active svg circle')
      return shape ? getComputedStyle(shape).fill : 'missing'
    })
    expect(!['none', 'missing'].includes(await activeIconFill()), `${width}px: tenant navigation's selected account icon is not filled (${await activeIconFill()})`)

    // 2. Edit profile: validation tied to the field, server failure kept on screen, success confirmed and focus returned.
    await page.getByRole('button', { name: 'Sửa hồ sơ' }).click()
    await page.getByRole('heading', { level: 1, name: 'Chỉnh sửa hồ sơ' }).waitFor()
    await layoutOk(width, 'edit profile')
    expect(!(await page.locator('main').textContent()).includes('OTP'), `${width}px: edit screen claims an OTP verification state`)
    const name = page.getByLabel('Họ và tên')
    await name.fill('A')
    await page.getByRole('button', { name: 'Lưu thay đổi' }).click()
    const invalid = await name.evaluate((el) => ({ invalid: el.getAttribute('aria-invalid'), described: document.getElementById(el.getAttribute('aria-describedby') || '')?.textContent, focused: el === document.activeElement }))
    expect(invalid.invalid === 'true' && invalid.described && invalid.focused, `${width}px: name error not tied to the field or not focused ${JSON.stringify(invalid)}`)
    mock.patch = 'error'
    await name.fill('Trần Minh Khoa')
    await page.getByRole('button', { name: 'Lưu thay đổi' }).click()
    await page.getByRole('alert').filter({ hasText: /không khả dụng|thử lại/i }).waitFor()
    expect(await page.getByRole('heading', { level: 1, name: 'Chỉnh sửa hồ sơ' }).count() === 1, `${width}px: a failed save left the edit screen`)
    mock.patch = 'ok'
    const before = patches.length
    await page.getByRole('button', { name: 'Lưu thay đổi' }).click()
    await page.getByRole('status').filter({ hasText: 'Đã lưu' }).waitFor()
    expect(JSON.stringify(patches.at(-1)) === JSON.stringify({ full_name: 'Trần Minh Khoa' }) && patches.length === before + 1, `${width}px: unexpected PATCH ${JSON.stringify(patches.slice(before))}`)
    expect(await activeText() === 'Sửa hồ sơ', `${width}px: focus not returned to "Sửa hồ sơ" after saving (${await activeText()})`)

    // 3. Roles: an owned role switches screens; adding a role asks first and can be cancelled.
    await page.getByRole('button', { name: /Chủ cho thuê/ }).click()
    await page.waitForURL(/\/landlord$/)
    await page.locator('nav').getByRole('button', { name: 'Tài khoản' }).click()
    await page.getByRole('heading', { level: 1 }).first().waitFor()
    expect(!['none', 'missing'].includes(await activeIconFill()), `${width}px: landlord navigation's selected account icon is not filled (${await activeIconFill()})`)
    mock.roles = ['tenant']
    await signIn(); await openAccount()
    await page.getByRole('button', { name: /Chủ cho thuê/ }).click()
    const ask = page.getByRole('alert').filter({ hasText: 'không thể gỡ' })
    await ask.waitFor()
    await layoutOk(width, 'add-role confirmation')
    await ask.getByRole('button', { name: 'Huỷ' }).click()
    expect(await ask.count() === 0, `${width}px: cancelling the role confirmation did not close it`)

    // 4. Sign out ends the session and leaves the account screen.
    await page.getByRole('button', { name: 'Đăng xuất tài khoản' }).click()
    await page.waitForFunction(() => !localStorage.getItem('sb-sbmock-auth-token'))
    await page.waitForFunction(() => !location.pathname.startsWith('/account'))
    results.push({ width, ok: true })
  }

  // 5. 200% zoom: account and edit screens never scroll sideways.
  for (const width of [160, 195, 215]) {
    await page.setViewportSize({ width, height: 420 })
    mock.roles = ['tenant', 'landlord']
    await signIn(); await openAccount()
    let m = await measure()
    expect(m.overflow <= 0, `${width}px account: sideways ${m.overflow}px`)
    await page.getByRole('button', { name: 'Sửa hồ sơ' }).click()
    await page.getByRole('heading', { level: 1, name: 'Chỉnh sửa hồ sơ' }).waitFor()
    m = await measure()
    expect(m.overflow <= 0, `${width}px edit: sideways ${m.overflow}px`)
    results.push({ width, zoom: '200%' })
  }
  return results
}
