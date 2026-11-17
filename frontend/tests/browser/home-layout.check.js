// Browser check for the real tenant Home layout on phones: it is full width like SafeRoom and its bottom navigation has the same
// size, position and safe-area handling as SafeRoom's (compared in the same viewport). Not part of `node --test`.
// MOCKED: Supabase auth and every API request are answered in the browser by an in-memory fake; nothing reaches a real host. Same server as tenant-home:
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome   (or --browser=webkit) && playwright-cli run-code --filename=tests/browser/home-layout.check.js
// Throws on the first failed expectation; returns one measurement row per width.
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`home-layout: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'nguoi.thue@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const respond = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const rooms = Array.from({ length: 12 }, (_unused, index) => ({
    listing_id: `00000000-0000-4000-8000-${String(index + 1).padStart(12, '0')}`,
    title: `Phòng trọ rất rộng rãi thoáng mát số ${index + 1} gần trường đại học, có ban công, chỗ để xe máy, máy giặt chung và bếp riêng cho từng phòng`,
    description: 'Mô tả', province: 'Thành phố Hồ Chí Minh', district: `Quận Bình Thạnh phường mẫu số ${index + 1}`, rent_vnd: 2500000 + index * 250000, deposit_vnd: null,
    area_m2: '25.50', availability: 'available', available_from: null, amenities: [], published_at: '2026-11-05T03:00:00Z', images: [], costs: [],
  }))
  await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => route.request().method() === 'OPTIONS'
    ? route.fulfill({ status: 204, headers: cors })
    : route.fulfill({ status: 200, headers: cors, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) }))
  await page.context().route(`${API}/**`, (route) => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (path === '/api/v1/me') return respond(route, 200, { user_id: user.id, full_name: 'Người Thuê', phone: null, phone_sharing_consent_at: null, roles: ['tenant'] })
    if (path === '/api/v1/rooms') {
      const limit = Number(url.searchParams.get('limit')), offset = Number(url.searchParams.get('offset'))
      return respond(route, 200, { items: rooms.slice(offset, offset + limit), limit, offset, has_more: offset + limit < rooms.length })
    }
    return respond(route, 404, { error: { code: 'RESOURCE_NOT_ACCESSIBLE', message: 'x', request_id: 'r' } })
  })

  await page.goto(`${LIVE}/`)
  await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, session)

  // Geometry of the bottom navigation, read the same way on both screens (five buttons; the AI button is the third).
  const navGeometry = () => page.evaluate(() => {
    const nav = document.querySelector('nav[aria-label="Điều hướng chính"]')
    const box = (el) => { const r = el.getBoundingClientRect(); return { left: r.left, top: r.top, width: r.width, height: r.height, right: r.right, bottom: r.bottom } }
    const buttons = [...nav.querySelectorAll('button')]
    const first = buttons[3].querySelector('svg, img') // inactive on both screens (the first and second buttons swap their active state)
    const ring = buttons[2].querySelector('.safe-room__ai-button')
    const active = buttons.findIndex((button) => button.getAttribute('aria-current') === 'page')
    const style = getComputedStyle(nav)
    const labelsInside = buttons.every((button) => { const label = button.querySelector('span:last-child'); const l = label.getBoundingClientRect(), b = button.getBoundingClientRect(); return l.left >= b.left - 0.5 && l.right <= b.right + 0.5 })
    return { labelsInside, nav: box(nav), items: buttons.map(box), icon: box(first), ring: box(ring), active, position: style.position, fontSize: getComputedStyle(buttons[0].querySelector('span:last-child')).fontSize }
  })
  const close = (a, b, what) => expect(Math.abs(a - b) <= 1, `${what}: ${a} vs SafeRoom ${b}`)
  const rows = []

  for (const width of [320, 360, 390, 430]) {
    await page.setViewportSize({ width, height: 780 })
    await page.goto(`${LIVE}/safe-room`)
    await page.waitForFunction(() => !document.querySelector('.safe-room .sn-status--loading') && !!document.querySelector('.safe-room__listing'))
    const sr = await navGeometry()
    await page.goto(`${LIVE}/home`)
    await page.waitForFunction(() => document.querySelectorAll('.live-home__rooms article.home-room-card').length === 5)

    // Full width, no sideways scroll, nothing outside the viewport.
    const measured = await page.evaluate(() => {
      const main = document.querySelector('main.home-page').getBoundingClientRect()
      const outside = [...document.querySelectorAll('.live-home__rooms article, .live-home__categories, .home-search, .home-ai-banner, .home-guide')].filter((el) => { const r = el.getBoundingClientRect(); return r.left < -0.5 || r.right > innerWidth + 0.5 }).length
      const titles = [...document.querySelectorAll('.live-home__rooms .home-room-card__details strong')].map((el) => ({ lines: Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight)), scroll: el.scrollWidth - el.clientWidth }))
      return { mainLeft: main.left, mainWidth: main.width, vw: document.documentElement.clientWidth, scrollWidth: document.documentElement.scrollWidth, outside, titles, radius: getComputedStyle(document.querySelector('main.home-page')).borderTopLeftRadius }
    })
    expect(Math.abs(measured.mainWidth - measured.vw) <= 0.5 && Math.abs(measured.mainLeft) <= 0.5, `${width}px: main is ${measured.mainWidth}px wide at ${measured.mainLeft}, viewport ${measured.vw}`)
    expect(measured.scrollWidth === measured.vw, `${width}px: document scrollWidth ${measured.scrollWidth} != clientWidth ${measured.vw}`)
    expect(measured.outside === 0, `${width}px: ${measured.outside} elements stick out of the viewport`)
    expect(measured.titles.length === 5 && measured.titles.every((title) => title.lines <= 2 && title.scroll <= 0), `${width}px: titles are not clamped to 2 lines ${JSON.stringify(measured.titles)}`)
    expect(parseFloat(measured.radius) === 0, `${width}px: Home keeps rounded top corners (${measured.radius})`)

    // Same navigation as SafeRoom (within 1 px), tap targets, active state.
    const home = await navGeometry()
    close(home.nav.width, measured.vw, `${width}px nav width`)
    close(home.nav.left, 0, `${width}px nav left`)
    close(home.nav.bottom, 780, `${width}px nav bottom`)
    for (const key of ['top', 'height', 'width']) close(home.nav[key], sr.nav[key], `${width}px nav ${key}`)
    home.items.forEach((item, index) => { for (const key of ['left', 'top', 'width', 'height']) close(item[key], sr.items[index][key], `${width}px item ${index} ${key}`); expect(item.height >= 44 && item.width >= 44, `${width}px item ${index} tap target ${item.width}x${item.height}`) })
    for (const key of ['width', 'height']) { close(home.icon[key], sr.icon[key], `${width}px nav icon ${key}`); close(home.ring[key], sr.ring[key], `${width}px AI ring ${key}`) }
    for (const key of ['left', 'top']) close(home.ring[key], sr.ring[key], `${width}px AI ring ${key}`)
    close(parseFloat(home.fontSize), parseFloat(sr.fontSize), `${width}px label font size`)
    expect(home.active === 0 && sr.active === 1, `${width}px active item: Home ${home.active}, SafeRoom ${sr.active}`)
    expect(home.position === 'fixed', `${width}px Home nav is ${home.position}`)
    expect(home.labelsInside, `${width}px a nav label is wider than its button`)

    // The AI button does not cover its neighbours: the ring stays inside the third column.
    const [, second, third, fourth] = home.items
    expect(home.ring.left >= second.right - 1 && home.ring.right <= fourth.left + 1 && third.width >= home.ring.width, `${width}px the AI button overlaps a neighbouring button`)

    // Scrolled to the very end: the last content is fully above the nav and above the AI button.
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
    await page.waitForFunction(() => Math.abs(window.scrollY + innerHeight - document.documentElement.scrollHeight) < 1)
    const end = await page.evaluate(() => ({ guide: document.querySelector('.home-guide').getBoundingClientRect().bottom, ring: document.querySelector('.safe-room__navigation-item--ai .safe-room__ai-button').getBoundingClientRect().top, nav: document.querySelector('.safe-room__navigation').getBoundingClientRect().top }))
    expect(end.guide <= end.nav && end.guide <= end.ring, `${width}px the rental guide ends at ${end.guide}, nav starts ${end.nav}, AI button ${end.ring}`)

    // Safe area: a simulated inset (the app reads it through --sn-safe-bottom) adds padding to the bar and to the content.
    await page.addStyleTag({ content: ':root { --sn-safe-bottom: 34px !important; }' })
    const safe = await page.evaluate(() => ({ nav: parseFloat(getComputedStyle(document.querySelector('.safe-room__navigation')).paddingBottom), height: document.querySelector('.safe-room__navigation').getBoundingClientRect().height, content: parseFloat(getComputedStyle(document.querySelector('.home-page__content')).paddingBottom) }))
    expect(safe.nav >= 34 && safe.height >= home.nav.height + 34 - 1 && safe.content >= 34 + 83, `${width}px safe area not applied ${JSON.stringify(safe)}`)
    rows.push({ width, main: measured.mainWidth, nav: home.nav.width, navHeight: home.nav.height, saferoomNavHeight: sr.nav.height, ring: [home.ring.width, home.ring.top], saferoomRing: [sr.ring.width, sr.ring.top], overflow: measured.scrollWidth - measured.vw, guideGap: Math.round(end.nav - end.guide) })
  }
  return rows
}
