// Browser regression check for edge-to-edge production screens on phones (iPhone Safari hotfix): at 320-430 px wide and several
// heights every production screen must fill the viewport: no side margins, no letterboxing top/bottom, no rounded screen corners, no
// white page behind it. At >= 600 px the framed desktop/tablet look must remain. Every request is mocked in the browser.
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome && playwright-cli run-code --filename=tests/browser/fullscreen.check.js
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'a@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const json = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const CID = '11111111-1111-4111-8111-111111111111', RID = '22222222-2222-4222-8222-222222222222'
  let roles = ['tenant', 'landlord']
  let review = null
  await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (r) => r.request().method() === 'OPTIONS' ? r.fulfill({ status: 204, headers: cors }) : r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(r.request().url().includes('/user') ? user : session) }))
  await page.context().route(`${API}/**`, (r) => {
    const p = new URL(r.request().url()).pathname
    if (r.request().method() === 'OPTIONS') return r.fulfill({ status: 204, headers: cors })
    if (p === '/api/v1/me') return json(r, 200, { user_id: user.id, full_name: 'Nguyễn Văn A', phone: null, phone_sharing_consent_at: null, roles })
    if (p === '/api/v1/rooms') return json(r, 200, { items: [1, 2].map((i) => ({ listing_id: `00000000-0000-4000-8000-00000000000${i}`, title: `Phòng trọ mẫu ${i}`, description: 'Mẫu', province: 'TP. HCM', district: `Quận ${i}`, rent_vnd: 3000000, area_m2: '20.00', deposit_vnd: null, availability: 'available', available_from: null, amenities: [], published_at: '2026-11-01T00:00:00Z', costs: [], images: [] })), has_more: false })
    if (p === '/api/v1/contracts') return json(r, 200, { items: [], has_more: false })
    if (p.startsWith('/api/v1/reviews/')) return json(r, 200, review)
    return json(r, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
  })
  await page.goto(`${LIVE}/`)
  const fixtures = await page.evaluate(async () => { const m = await import('/src/features/contract-review/devPreviewData.ts'); return Object.fromEntries(m.devScenarios.map((s) => [s.id, s.review])) })
  const dto = (id) => ({ ...fixtures[id], review_id: RID, contract_id: CID })
  const signIn = async () => { await page.goto(`${LIVE}/`); await page.evaluate((s) => localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(s)), session) }
  const signOut = async () => { await page.goto(`${LIVE}/`); await page.evaluate(() => localStorage.clear()) }

  const failures = []
  // The screen element must cover the whole viewport: from the left edge to the right edge, from the top, down to the bottom edge.
  const check = async (label, width, height, selector = 'main') => {
    const info = await page.evaluate(({ selector, canvas }) => {
      const el = document.querySelector(selector)
      if (!el) return { missing: true }
      const r = el.getBoundingClientRect(), cs = getComputedStyle(el)
      const radii = [cs.borderTopLeftRadius, cs.borderTopRightRadius, cs.borderBottomLeftRadius, cs.borderBottomRightRadius].map(parseFloat)
      const bg = (node) => getComputedStyle(node).backgroundColor
      return {
        left: Math.round(r.left * 10) / 10, right: Math.round((innerWidth - r.right) * 10) / 10, top: Math.round(r.top * 10) / 10,
        bottomGap: Math.round((innerHeight - r.bottom) * 10) / 10, // > 0 = uncovered band at the bottom; < 0 = taller than the viewport (it scrolls)
        radius: Math.max(...radii), rootBg: bg(document.documentElement), bodyBg: bg(document.body),
        sideways: document.documentElement.scrollWidth - innerWidth, scrollY: Math.round(scrollY),
      }
    }, { selector })
    if (info.missing) return failures.push(`${width}x${height} ${label}: no ${selector}`)
    if (info.left > 0.5 || info.right > 0.5) failures.push(`${width}x${height} ${label}: side margins ${info.left}/${info.right}px`)
    if (info.top > 0.5) failures.push(`${width}x${height} ${label}: top gap ${info.top}px`)
    if (info.bottomGap > 0.5) failures.push(`${width}x${height} ${label}: uncovered band of ${info.bottomGap}px at the bottom`)
    if (info.radius > 0) failures.push(`${width}x${height} ${label}: rounded screen corners (${info.radius}px)`)
    if (/^rgb\(255, 255, 255\)$/.test(info.rootBg) && /^rgba\(0, 0, 0, 0\)$/.test(info.bodyBg)) failures.push(`${width}x${height} ${label}: white page behind the screen (no html/body background)`)
    if (info.sideways > 0) failures.push(`${width}x${height} ${label}: sideways scroll ${info.sideways}px`)
  }
  const SIZES = [[320, 700], [360, 780], [375, 812], [390, 844], [430, 932], [390, 500], [320, 400]]
  for (const [w, h] of SIZES) {
    await page.setViewportSize({ width: w, height: h })
    // Splash (public entry): captured before it hands over to onboarding.
    await signOut(); await page.goto(`${LIVE}/`); await page.waitForSelector('.splash'); await check('splash', w, h, '.splash')
    await page.getByRole('button', { name: /Đăng nhập/ }).first().waitFor({ timeout: 6000 }); await check('onboarding', w, h)
    await page.getByRole('button', { name: /Đăng nhập/ }).first().click(); await check('login', w, h)
    await page.getByRole('button', { name: 'Đăng ký ngay' }).click(); await check('register', w, h)
    // Signed in, no role: role selection.
    roles = []; await signIn(); await page.goto(`${LIVE}/account`); await page.getByRole('heading', { level: 1 }).first().waitFor(); await check('role selection', w, h)
    roles = ['tenant', 'landlord']; await signIn()
    for (const [path, label, ready] of [
      ['/safe-room', 'saferoom', () => page.waitForSelector('.room-card')],
      ['/ai-review', 'ai upload', () => page.getByRole('heading', { level: 1 }).first().waitFor()],
      ['/contracts', 'contracts', () => page.getByRole('heading', { level: 1 }).first().waitFor()],
      ['/account', 'account', () => page.getByRole('heading', { level: 1 }).first().waitFor()],
      ['/landlord', 'landlord home', () => page.getByRole('heading', { level: 1 }).first().waitFor()],
      ['/landlord/rooms', 'landlord rooms', () => page.getByRole('heading', { level: 1 }).first().waitFor()],
      ['/landlord/create-listing', 'listing form', () => page.getByRole('heading', { level: 1 }).first().waitFor()],
    ]) { await page.goto(`${LIVE}${path}`); await ready(); await page.waitForTimeout(250); await check(label, w, h) }
    review = dto('processing'); await page.goto(`${LIVE}/ai-review?review=${RID}`); await page.getByRole('heading', { name: 'Đang xử lý' }).waitFor(); await check('ai status', w, h)
    review = dto('v11-needs-attention'); await page.goto(`${LIVE}/ai-review?review=${RID}`); await page.getByRole('button', { name: 'Xem báo cáo' }).click(); await page.getByRole('heading', { level: 1, name: 'Báo cáo chi tiết' }).waitFor(); await check('ai report', w, h)
  }

  // Desktop/tablet keeps its framed look: a centred card narrower than the window (>= 600 px).
  await page.setViewportSize({ width: 1000, height: 900 })
  await signIn(); await page.goto(`${LIVE}/safe-room`); await page.waitForSelector('.room-card')
  const framed = await page.evaluate(() => { const r = document.querySelector('main').getBoundingClientRect(); return { left: Math.round(r.left), width: Math.round(r.width), radius: parseFloat(getComputedStyle(document.querySelector('main')).borderTopLeftRadius) } })
  if (!(framed.left > 0 && framed.width <= 800)) failures.push(`1000x900 saferoom: desktop frame lost ${JSON.stringify(framed)}`)
  return { sizes: SIZES.length, count: failures.length, failures: failures.slice(0, 60) }
}
