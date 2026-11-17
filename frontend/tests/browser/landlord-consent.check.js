// Browser check for the landlord phone-sharing consent in the profile editor (MS-2 T8). Not part of `node --test`.
// MOCKED: Supabase auth and every API request are answered in the browser by an in-memory fake that follows the backend rule
// (a PATCH that changes the phone clears the consent; consent needs a phone). NOT evidence about the real backend; nothing reaches
// Supabase, the backend or any other host. Dev server, then Chromium and WebKit:
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli -s=<name> open --browser=chrome   (or --browser=webkit) && playwright-cli -s=<name> run-code --filename=tests/browser/landlord-consent.check.js
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`landlord-consent: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000bb', aud: 'authenticated', role: 'authenticated', email: 'chu.tro@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const respond = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const mock = { roles: ['landlord'], name: 'Chủ Trọ Mẫu', phone: '+84901234567', consentAt: null }
  const patches = []
  const hosts = new Set()
  page.on('request', (request) => { const url = request.url(); if (/^https?:/.test(url)) hosts.add(new URL(url).host) })
  await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (route.request().url().includes('/logout')) return route.fulfill({ status: 204, headers: cors })
    return respond(route, 200, route.request().url().includes('/user') ? user : session)
  })
  const profile = () => ({ user_id: user.id, full_name: mock.name, phone: mock.phone, phone_sharing_consent_at: mock.consentAt, roles: mock.roles })
  await page.context().route(`${API}/**`, (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (path === '/api/v1/me' && req.method() === 'PATCH') {
      const body = req.postDataJSON()
      patches.push(body)
      if (body.full_name) mock.name = body.full_name
      if (body.phone) { mock.phone = body.phone; mock.consentAt = null } // backend: a new phone clears the consent
      if ('phone_sharing_consent' in body) mock.consentAt = body.phone_sharing_consent ? '2026-11-17T00:00:00Z' : null
      return respond(route, 200, profile())
    }
    if (path === '/api/v1/me') return respond(route, 200, profile())
    if (path.startsWith('/api/v1/')) return respond(route, 200, { items: [], limit: 20, offset: 0, has_more: false })
    return respond(route, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
  })

  const results = []
  const consent = () => page.getByRole('checkbox', { name: /Cho phép người thuê đã đăng nhập xem số điện thoại/ })
  const phoneField = () => page.locator('#edit-profile-phone')
  const signIn = async () => {
    await page.goto(`${LIVE}/`)
    await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, session)
  }
  const openEditor = async () => {
    await page.goto(`${LIVE}/account`)
    await page.getByRole('button', { name: 'Sửa hồ sơ' }).click()
    await page.getByRole('heading', { level: 1, name: 'Chỉnh sửa hồ sơ' }).waitFor()
  }
  const save = async () => {
    const before = patches.length
    await page.getByRole('button', { name: 'Lưu thay đổi' }).click()
    await page.getByRole('button', { name: 'Sửa hồ sơ' }).waitFor({ timeout: 8000 }) // back on the account screen
    expect(patches.length === before + 1, `expected exactly one PATCH, got ${patches.length - before}`)
    return patches.at(-1)
  }
  const keys = (body) => JSON.stringify(Object.keys(body).sort())
  await page.setViewportSize({ width: 390, height: 780 })

  // 1. Landlord with a phone and no consent: box enabled and unticked; ticking it sends ONLY phone_sharing_consent.
  await signIn()
  await openEditor()
  expect(await consent().isEnabled() && !(await consent().isChecked()), 'box is not enabled+unticked for a landlord with a valid phone and no consent')
  await consent().check()
  const tick = await save()
  expect(keys(tick) === '["phone_sharing_consent"]' && tick.phone_sharing_consent === true, `consent toggle sent ${JSON.stringify(tick)}`)
  await page.reload() // the saved state comes back from /me, not from local component state
  await page.getByRole('button', { name: 'Sửa hồ sơ' }).click()
  await page.getByRole('heading', { level: 1, name: 'Chỉnh sửa hồ sơ' }).waitFor()
  expect(await consent().isChecked(), 'saved consent is not ticked after reload')
  results.push('tick ok')

  // 2. Phone change while the box is ticked: ONLY phone is sent (no consent field); the saved state shows the box unticked.
  await phoneField().fill('0912345678')
  expect(await consent().isChecked() && await consent().isEnabled(), 'box changed before saving')
  const changed = await save()
  expect(keys(changed) === '["phone"]' && changed.phone === '0912345678', `phone change sent ${JSON.stringify(changed)}`)
  expect(mock.consentAt === null, 'fake backend did not clear the consent (mock rule)')
  await page.getByRole('button', { name: 'Sửa hồ sơ' }).click() // same page, no reload: local state after the save
  await page.getByRole('heading', { level: 1, name: 'Chỉnh sửa hồ sơ' }).waitFor()
  expect(!(await consent().isChecked()) && await consent().isEnabled(), 'after a phone change the box is not unticked (no reload)')
  await page.reload()
  await page.getByRole('button', { name: 'Sửa hồ sơ' }).click()
  await page.getByRole('heading', { level: 1, name: 'Chỉnh sửa hồ sơ' }).waitFor()
  expect(!(await consent().isChecked()), 'after a phone change the box is not unticked (after reload)')
  results.push('phone change ok')

  // 3. Box needs a valid phone: empty or invalid phone disables and unticks it; a valid one enables it again.
  await consent().check()
  await phoneField().fill('')
  expect(await consent().isDisabled() && !(await consent().isChecked()), 'empty phone: box is enabled or still ticked')
  await phoneField().fill('123')
  expect(await consent().isDisabled() && !(await consent().isChecked()), 'invalid phone: box is enabled or still ticked')
  await phoneField().fill('0912345678')
  expect(await consent().isEnabled(), 'valid phone: box stays disabled')
  results.push('disabled ok')

  // 4. Untick sends only phone_sharing_consent=false.
  await consent().check()
  await save()
  await page.getByRole('button', { name: 'Sửa hồ sơ' }).click()
  await page.getByRole('heading', { level: 1, name: 'Chỉnh sửa hồ sơ' }).waitFor()
  await consent().uncheck()
  const off = await save()
  expect(keys(off) === '["phone_sharing_consent"]' && off.phone_sharing_consent === false, `untick sent ${JSON.stringify(off)}`)
  results.push('untick ok')

  // 5. A landlord with NO phone saved: box disabled from the start; a tenant-only account has no box at all.
  mock.phone = null; mock.consentAt = null
  await openEditor()
  expect(await consent().isDisabled() && !(await consent().isChecked()), 'landlord without phone: box enabled or ticked')
  mock.roles = ['tenant']
  await openEditor()
  expect(await page.getByRole('checkbox').count() === 0, 'a tenant-only account sees the consent box')
  results.push('no phone / tenant ok')

  // 6. A landlord with a saved phone cannot blank it: the error is shown, no PATCH goes out, the consent stays.
  mock.roles = ['landlord']; mock.phone = '+84901234567'; mock.consentAt = '2026-11-17T00:00:00Z'
  await openEditor()
  expect(await consent().isChecked(), 'step 6: consent not ticked at start')
  await phoneField().fill('')
  const patchesBefore = patches.length
  await page.getByRole('button', { name: 'Lưu thay đổi' }).click()
  await page.getByText('Không thể xóa số điện thoại đã lưu. Hãy nhập số mới.').first().waitFor({ timeout: 8000 })
  await page.waitForTimeout(500)
  expect(patches.length === patchesBefore, `blanking the phone sent ${patches.length - patchesBefore} PATCH`)
  expect(mock.phone === '+84901234567' && mock.consentAt !== null, 'fake backend state changed')
  await page.reload()
  await page.getByRole('button', { name: 'Sửa hồ sơ' }).click()
  await page.getByRole('heading', { level: 1, name: 'Chỉnh sửa hồ sơ' }).waitFor()
  expect(await consent().isChecked(), 'consent is not ticked after reload')
  results.push('blank phone refused ok')

  const allowed = new Set(['localhost:5182', 'sbmock.localhost:54321', 'apimock.localhost:8000'])
  expect([...hosts].every((host) => allowed.has(host)), `requests left the mocked origins: ${[...hosts].join(', ')}`)
  return { results, patches, hosts: [...hosts], note: 'MOCKED in-memory backend; not real backend evidence' }
}
