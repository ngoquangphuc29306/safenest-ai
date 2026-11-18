// Browser check for GAP-04 (admin listing moderation screen). Not part of `node --test`.
// MOCKED: Supabase auth and every API request (queue, version detail, image bytes, moderation) are answered in the browser by an
// in-memory fake. It is NOT evidence about the real backend or the real database; nothing reaches any host except the two mock origins.
// Dev server (placeholder public values), then Chromium and WebKit:
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5195 --strictPort
//   playwright-cli -s=gap04 open --browser=chrome   (or --browser=webkit) && playwright-cli -s=gap04 run-code --filename=tests/browser/admin-moderation.check.js
async page => {
  let at = 'start'
  try { return await (async () => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5195'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`admin-moderation: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'quan.tri@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==', 'base64')

  // ---- in-memory fake backend ---------------------------------------------------------------------------------------
  const vid = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
  const img = (n) => `00000000-0000-4000-9000-${String(n).padStart(12, '0')}`
  const lid = (n) => `00000000-0000-4000-a000-${String(n).padStart(12, '0')}`
  const makeVersion = (n, extra = {}) => ({
    id: vid(n), version_number: 1, status: 'pending_review', title: `Tin chờ duyệt số ${n}`, description: `Mô tả riêng của tin ${n}`,
    address_line: `${n} Đường Mẫu`, province: 'Đà Nẵng', district: 'Hải Châu', ward: 'Thạch Thang', latitude: null, longitude: null,
    rent_vnd: 3200000, deposit_vnd: 1500000, area_m2: '25.50', availability: 'available', available_from: '2026-12-01',
    amenities: ['Wi-Fi', 'Máy lạnh'], rejection_reason: null, images: [], costs: [], ...extra,
  })
  const versions = {
    1: makeVersion(1, {
      images: [{ id: img(1), media_id: null, display_order: 0, alt_text: 'Phòng khách' }, { id: img(2), media_id: null, display_order: 1, alt_text: null }],
      costs: [
        { cost_type: 'Điện', disclosure_status: 'specified', amount_vnd: 3500, billing_period: 'kWh', notes: null },
        { cost_type: 'Nước', disclosure_status: 'unknown', amount_vnd: null, billing_period: null, notes: null },
      ],
    }),
    2: makeVersion(2), 3: makeVersion(3), 4: makeVersion(4),
  }
  const queueItem = (n) => ({ id: vid(n), listing_id: lid(n), version_number: 1, status: 'pending_review', title: `Tin chờ duyệt số ${n}`, submitted_at: `2026-11-0${n}T03:00:00Z` })
  const fake = { roles: ['admin'], queue: [1, 2, 3], pageSize: 20, moreDelay: 0, moderateDelay: 0, moderate: [], calls: [], bodies: [], imageCalls: 0 }
  const count = (prefix) => fake.calls.filter((call) => call.startsWith(prefix)).length
  const respond = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const fail = (route, status, code) => respond(route, status, { error: { code, message: 'SECRET server text', request_id: 'r' } })

  // The CLI's own page holds dialogs as modal state; a dedicated page lets this check answer window.confirm itself.
  page = await page.context().newPage()
  const hosts = new Set()
  page.on('request', (request) => { const url = request.url(); if (/^https?:/.test(url)) hosts.add(new URL(url).host) })
  const dialogs = []
  let dialogAnswer = true
  page.on('dialog', (dialog) => { dialogs.push(dialog.message()); return dialogAnswer ? dialog.accept() : dialog.dismiss() })
  // Object URL bookkeeping: every URL made for an image must be revoked when the detail is left.
  await page.addInitScript(() => {
    const created = [], revoked = []
    const make = URL.createObjectURL.bind(URL), revoke = URL.revokeObjectURL.bind(URL)
    URL.createObjectURL = (blob) => { const url = make(blob); created.push(url); return url }
    URL.revokeObjectURL = (url) => { revoked.push(url); return revoke(url) }
    window.__objectUrls = { created, revoked }
  })
  await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (route.request().url().includes('/logout')) return route.fulfill({ status: 204, headers: cors })
    return route.fulfill({ status: 200, headers: cors, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) })
  })
  await page.context().route(`${API}/**`, async (route) => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname, method = req.method()
    if (method === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    fake.calls.push(`${method} ${path}`)
    if (path === '/api/v1/me') return respond(route, 200, { user_id: user.id, full_name: 'Quản Trị', phone: null, phone_sharing_consent_at: null, roles: fake.roles })
    if (path.startsWith('/api/v1/admin/')) {
      if (req.headers()['authorization'] !== 'Bearer mock.token.value') return fail(route, 401, 'AUTHENTICATION_REQUIRED')
      if (!fake.roles.includes('admin')) return fail(route, 403, 'FORBIDDEN')
      if (path === '/api/v1/admin/listing-versions') {
        const offset = Number(url.searchParams.get('offset'))
        if (offset > 0 && fake.moreDelay) await new Promise((resolve) => setTimeout(resolve, fake.moreDelay))
        return respond(route, 200, { items: fake.queue.slice(offset, offset + fake.pageSize).map(queueItem), limit: fake.pageSize, offset, has_more: offset + fake.pageSize < fake.queue.length })
      }
      const segs = path.replace('/api/v1/admin/listing-versions/', '').split('/')
      const n = Number(segs[0].slice(-12))
      if (segs.length === 1) return versions[n] ? respond(route, 200, versions[n]) : fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
      if (segs[1] === 'images') {
        fake.imageCalls += 1
        return route.fulfill({ status: 200, headers: { ...cors, 'cache-control': 'no-store', 'x-content-type-options': 'nosniff' }, contentType: 'image/png', body: PNG }).catch(() => {})
      }
      if (segs[1] === 'moderation' && method === 'POST') {
        fake.bodies.push(JSON.parse(req.postData() ?? '{}'))
        const answer = fake.moderate.shift() ?? 204
        if (fake.moderateDelay) await new Promise((resolve) => setTimeout(resolve, fake.moderateDelay))
        if (answer === 409) { fake.queue = fake.queue.filter((x) => x !== n); return fail(route, 409, 'CONFLICT') }
        if (answer === 403) return fail(route, 403, 'FORBIDDEN')
        fake.queue = fake.queue.filter((x) => x !== n)
        return route.fulfill({ status: 204, headers: cors }).catch(() => {})
      }
    }
    return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
  })

  // ---- helpers ------------------------------------------------------------------------------------------------------
  const signIn = async () => {
    await page.goto(`${LIVE}/`)
    await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, session)
  }
  const pathNow = () => new URL(page.url()).pathname
  const waitPath = (path) => page.waitForFunction((expected) => location.pathname === expected, path, { timeout: 8000 })
  const heading = () => page.getByRole('heading', { name: 'Kiểm duyệt tin đăng', level: 1 })
  const row = (n) => page.getByRole('button', { name: new RegExp(`Tin chờ duyệt số ${n}\\b`) })
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  const submit = (name) => page.getByRole('button', { name, exact: true })
  const disabled = async (name) => (await submit(name).getAttribute('aria-disabled')) === 'true'
  const reason = () => page.getByLabel(/^Lý do/)
  const reset = (roles, queue = [1, 2, 3]) => { fake.roles = roles; fake.queue = queue; fake.pageSize = 20; fake.moreDelay = 0; fake.moderateDelay = 0; fake.moderate = []; fake.calls = []; fake.bodies = []; dialogs.length = 0; dialogAnswer = true }
  const openDetail = async (n) => { await row(n).click(); await page.getByRole('heading', { name: `Tin chờ duyệt số ${n}`, level: 2 }).waitFor({ timeout: 8000 }) }
  const backToQueue = () => page.getByRole('button', { name: 'Quay lại hàng chờ' }).click()
  const queueCalls = () => fake.calls.filter((call) => call === 'GET /api/v1/admin/listing-versions').length
  const posts = () => count('POST /api/v1/admin/listing-versions/')

  // 1. Admin-only account: lands on moderation after sign-in, never sees role selection, sees the queue oldest first.
  at = 'admin-only landing'
  reset(['admin'])
  await page.setViewportSize({ width: 375, height: 780 })
  await signIn()
  await page.goto(`${LIVE}/`)
  await waitPath('/admin/moderation')
  await heading().waitFor({ timeout: 8000 })
  expect(await page.getByText('Chọn vai trò').count() === 0, 'role selection was shown to an admin-only account')
  await row(1).waitFor({ timeout: 8000 })
  const order = await page.locator('.admin-queue button').allInnerTexts()
  expect(order.length === 3 && order[0].includes('số 1') && order[1].includes('số 2') && order[2].includes('số 3'), `queue order: ${JSON.stringify(order)}`)
  expect(await overflow() <= 0, `horizontal overflow on the queue: ${await overflow()}`)
  expect(await page.getByRole('button', { name: 'Về ứng dụng' }).count() === 0, '"Về ứng dụng" shown to an admin-only account')

  // 2. "Tải thêm" with a small page size.
  at = 'pagination'
  fake.pageSize = 2
  await page.reload()
  await row(2).waitFor({ timeout: 8000 })
  expect(await row(3).count() === 0, 'third item shown before "Tải thêm"')
  await page.getByRole('button', { name: 'Tải thêm' }).click()
  await row(3).waitFor({ timeout: 8000 })
  expect(await page.getByRole('button', { name: 'Tải thêm' }).count() === 0, '"Tải thêm" still shown on the last page')
  fake.pageSize = 20

  // 3. Detail: fields, unknown cost is not 0, image from the admin image route, hint.
  at = 'detail'
  await openDetail(1)
  const text = await page.locator('main').innerText()
  for (const part of ['Mô tả riêng của tin 1', '1 Đường Mẫu', 'Thạch Thang', 'Hải Châu', 'Đà Nẵng', '3.200.000', '1.500.000', '25.5 m²', '01/12/2026', 'Wi-Fi', 'Máy lạnh', 'Điện', 'Nước', 'Duyệt không làm tin hiển thị nếu chủ trọ đang ẩn tin.']) {
    expect(text.includes(part), `detail does not show "${part}"`)
  }
  expect(await page.getByText('Chưa công bố').count() >= 1, 'unknown cost is not shown as unpublished')
  expect(!/Nước[^\n]*\b0\s?đ/.test(text), 'unknown cost rendered as 0')
  await page.waitForFunction(() => document.querySelectorAll('main img').length === 2 && [...document.querySelectorAll('main img')].every((i) => i.complete && i.naturalWidth > 0), null, { timeout: 8000 })
  const srcs = await page.locator('main img').evaluateAll((list) => list.map((i) => i.src))
  expect(srcs.every((src) => src.startsWith('blob:')), `image sources are not object URLs: ${srcs}`)
  // Dev StrictMode may repeat a request once (the first is aborted), so the route is hit at least once per image, never for another version.
  expect(fake.imageCalls >= 2 && count(`GET /api/v1/admin/listing-versions/${vid(1)}/images/${img(1)}/content`) >= 1, 'image bytes not requested through the admin image route')
  expect(await overflow() <= 0, `horizontal overflow on the detail: ${await overflow()}`)
  // Keyboard: the three actions follow the textarea in order.
  await reason().focus()
  const focusOrder = []
  for (let i = 0; i < 3; i += 1) { await page.keyboard.press('Tab'); focusOrder.push(await page.evaluate(() => document.activeElement?.textContent?.trim())) }
  expect(focusOrder.join('|') === 'Duyệt|Yêu cầu bổ sung|Từ chối', `keyboard order after the textarea: ${focusOrder}`)

  // 4. Reason validation: empty / whitespace / 201 chars never reach confirm or the network.
  at = 'reason validation'
  for (const name of ['Từ chối', 'Yêu cầu bổ sung']) {
    for (const value of ['', '   \n ', 'a'.repeat(201)]) {
      await reason().fill(value)
      expect(await disabled(name), `"${name}" is not aria-disabled for a reason of ${value.length} chars`)
      await submit(name).click({ force: true })
    }
  }
  expect(posts() === 0 && dialogs.length === 0, 'an invalid reason reached confirm or the network')
  await reason().fill('a'.repeat(200))
  expect(!(await disabled('Từ chối')), '"Từ chối" disabled for 200 chars')
  expect((await page.locator('main').innerText()).includes('0 ký tự còn lại'), 'remaining count not shown')
  await reason().fill('')
  expect(!(await disabled('Duyệt')), '"Duyệt" must not need a reason')

  // 5. Leaving the detail revokes every object URL it made.
  at = 'revoke'
  await backToQueue()
  await row(1).waitFor({ timeout: 8000 })
  const urls = await page.evaluate(() => window.__objectUrls)
  expect(urls.created.length === 2 && urls.created.every((url) => urls.revoked.includes(url)), `object URLs created ${urls.created.length}, revoked ${urls.revoked.length}`)

  // 5b. Opening a detail and leaving at once never leaves an unrevoked object URL, even if an image answers late.
  at = 'late image'
  await openDetail(1)
  await backToQueue()
  await row(1).waitFor({ timeout: 8000 })
  await page.waitForTimeout(500)
  const late = await page.evaluate(() => window.__objectUrls)
  expect(late.created.every((url) => late.revoked.includes(url)), `late image left an unrevoked URL: created ${late.created.length}, revoked ${late.revoked.length}`)

  // 6. Approve: confirm -> 204 -> item gone. Dismissing the confirm sends nothing.
  at = 'approve'
  await openDetail(1)
  dialogAnswer = false
  await submit('Duyệt').click()
  expect(posts() === 0 && dialogs.length === 1, 'dismissed confirm still sent a request')
  dialogAnswer = true
  await submit('Duyệt').click()
  await row(2).waitFor({ timeout: 8000 })
  expect(await row(1).count() === 0, 'approved item is still in the queue')
  expect(fake.bodies.length === 1 && JSON.stringify(fake.bodies[0]) === '{"decision":"approved"}', `approve body ${JSON.stringify(fake.bodies)}`)
  expect(pathNow() === '/admin/moderation', 'path changed after approve')

  // 7. A second approve answered 409: copy shown, queue reloaded (the other admin's item is gone).
  at = '409'
  fake.moderate = [409]
  await openDetail(2)
  const queueBefore = queueCalls()
  await submit('Duyệt').click()
  await page.getByText('Tin này đã được xử lý bởi người khác.').waitFor({ timeout: 8000 })
  await row(3).waitFor({ timeout: 8000 })
  expect(queueCalls() > queueBefore, 'queue was not reloaded after 409')
  expect(await row(2).count() === 0, 'the item handled by another admin is still listed')

  // 8. needs_more_info sends the trimmed reason.
  at = 'needs more info'
  await openDetail(3)
  await reason().fill('  Cần thêm ảnh phòng tắm  ')
  await submit('Yêu cầu bổ sung').click()
  await page.getByText('Không có tin chờ duyệt.').waitFor({ timeout: 8000 })
  expect(JSON.stringify(fake.bodies.at(-1)) === '{"decision":"needs_more_info","reason":"Cần thêm ảnh phòng tắm"}', `needs_more_info body ${JSON.stringify(fake.bodies.at(-1))}`)

  // 9. 403 copy, announced as an alert.
  at = '403'
  fake.queue = [4]; fake.moderate = [403]
  await page.reload()
  await openDetail(4)
  await reason().fill('Không đúng sự thật')
  await submit('Từ chối').click()
  await page.getByText('Tài khoản không có quyền quản trị.').waitFor({ timeout: 8000 })
  expect(await page.getByRole('alert').count() >= 1, 'error is not announced (role=alert)')

  // 10. Sign out returns to onboarding.
  at = 'sign out'
  await page.getByRole('button', { name: 'Đăng xuất' }).click()
  await page.getByText('Bạn đã có tài khoản?').waitFor({ timeout: 8000 })
  expect(pathNow() === '/', `path after sign out: ${pathNow()}`)

  // 11. Tenant: the admin URL lands on SafeRoom and not one admin request is made.
  at = 'tenant'
  reset(['tenant'])
  await signIn()
  await page.goto(`${LIVE}/admin/moderation`)
  await waitPath('/safe-room')
  await page.waitForTimeout(500)
  expect(count('GET /api/v1/admin/') === 0 && count('POST /api/v1/admin/') === 0, `tenant made admin requests: ${fake.calls.filter((c) => c.includes('/admin/'))}`)
  await page.goto(`${LIVE}/account`)
  await page.getByRole('heading', { name: 'Vai trò hiện tại' }).waitFor({ timeout: 8000 })
  expect(await page.getByRole('button', { name: 'Kiểm duyệt tin đăng' }).count() === 0, 'tenant Account shows the moderation entry')

  // 12. Tenant + admin: Account shows the entry; "Về ứng dụng" returns to SafeRoom; a deep link survives a reload.
  at = 'tenant+admin'
  reset(['tenant', 'admin'])
  await signIn()
  await page.goto(`${LIVE}/account`)
  await page.getByRole('button', { name: 'Kiểm duyệt tin đăng' }).click()
  await waitPath('/admin/moderation')
  await row(1).waitFor({ timeout: 8000 })
  await page.getByRole('button', { name: 'Về ứng dụng' }).click()
  await waitPath('/safe-room')
  await page.goto(`${LIVE}/admin/moderation`)
  await heading().waitFor({ timeout: 8000 })
  expect(pathNow() === '/admin/moderation', 'deep link did not stay on /admin/moderation')

  // 13. "Tải thêm" in flight while an item is approved: the approved item does not come back and nothing is listed twice.
  at = 'load more vs approve'
  reset(['admin'])
  fake.pageSize = 2
  await signIn()
  await page.goto(`${LIVE}/admin/moderation`)
  await row(2).waitFor({ timeout: 8000 })
  fake.moreDelay = 1500
  await page.getByRole('button', { name: 'Tải thêm' }).click()
  await openDetail(1)
  await submit('Duyệt').click()
  await row(2).waitFor({ timeout: 8000 })
  await page.waitForTimeout(2000) // the delayed page has now answered
  fake.moreDelay = 0
  expect(await row(1).count() === 0, 'the approved item came back with the late page')
  await page.getByRole('button', { name: 'Tải thêm' }).click()
  await row(3).waitFor({ timeout: 8000 })
  const finalRows = await page.locator('.admin-queue button').allInnerTexts()
  expect(finalRows.length === 2 && finalRows[0].includes('số 2') && finalRows[1].includes('số 3'), `rows after the late page: ${JSON.stringify(finalRows)}`)

  // 14. A moderation answered after the admin left that version and opened another must not close or disturb the other detail.
  for (const [label, answer] of [['late 204', 204], ['late 409', 409]]) {
    at = label
    reset(['admin'])
    await signIn()
    await page.goto(`${LIVE}/admin/moderation`)
    await row(2).waitFor({ timeout: 8000 })
    fake.moderate = [answer]; fake.moderateDelay = 1200
    await openDetail(1)
    await submit('Duyệt').click()
    await backToQueue()
    await openDetail(2)
    const before = queueCalls()
    await page.waitForTimeout(2000) // the delayed answer for version 1 has now arrived
    for (let i = 0; answer === 409 && queueCalls() === before && i < 50; i += 1) await page.waitForTimeout(100)
    await page.waitForTimeout(300)
    fake.moderateDelay = 0
    expect(await page.getByRole('heading', { name: 'Tin chờ duyệt số 2', level: 2 }).count() === 1, `${label}: the other detail was closed`)
    expect(await page.getByText('Tin này đã được xử lý bởi người khác.').count() === 0, `${label}: a stale notice appeared over the other detail`)
    await backToQueue()
    await row(2).waitFor({ timeout: 8000 })
    expect(await row(1).count() === 0, `${label}: version 1 is still in the queue`)
    if (answer === 409) expect(queueCalls() > before, `${label}: queue was not reloaded`)
  }

  const allowed = new Set([new URL(LIVE).host, 'sbmock.localhost:54321', 'apimock.localhost:8000'])
  expect([...hosts].every((host) => allowed.has(host)), `unexpected hosts ${[...hosts]}`)
  return `admin-moderation: all cases passed (${[...hosts].join(', ')})`
  })() } catch (error) { throw new Error(`${error.message} [at: ${at}]`) } finally { await page.close().catch(() => {}) }
}
