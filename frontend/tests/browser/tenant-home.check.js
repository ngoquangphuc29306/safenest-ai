// Browser check for the real tenant Home (MS-2 phase H): "Trang chủ" in the bottom navigation, /home with the newest public rooms
// from the API, search and quick categories that open SafeRoom with a real filter. Not part of `node --test`.
// MOCKED: Supabase auth and every API request are answered in the browser by an in-memory fake. It is NOT evidence about the real
// backend; nothing reaches Supabase, the backend or any other host. Same server as the other live checks:
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome   (or --browser=webkit) && playwright-cli run-code --filename=tests/browser/tenant-home.check.js
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`tenant-home: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'nguoi.thue@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==', 'base64')
  const nbsp = new RegExp(String.fromCharCode(160), 'g')

  // ---- in-memory fake backend ---------------------------------------------------------------------------------------
  const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
  const imageId = (n) => `00000000-0000-4000-9000-${String(n).padStart(12, '0')}`
  const rooms = Array.from({ length: 12 }, (_unused, index) => {
    const n = index + 1
    return {
      listing_id: id(n), title: `Phòng thật số ${n} gần trường đại học, có ban công và chỗ để xe máy`, description: `Mô tả ${n}`, province: n % 2 ? 'Đà Nẵng' : 'Hà Nội',
      district: `Quận mẫu ${n}`, rent_vnd: 1500000 + n * 500000, deposit_vnd: null, area_m2: `${15 + n * 2}.00`, availability: 'available', available_from: null,
      amenities: [], published_at: '2026-11-05T03:00:00Z', images: n === 1 || n === 3 ? [{ display_order: 0, alt_text: null }] : [], costs: [],
    }
  })
  const imageLists = { [id(1)]: [{ image_id: imageId(1), display_order: 0, alt_text: null, content_url: `/api/v1/rooms/${id(1)}/images/${imageId(1)}/content` }], [id(3)]: [] }
  const fake = { roles: ['tenant'], rooms: 'ok', calls: [], listQueries: [] }
  const respond = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const fail = (route, status, code) => respond(route, status, { error: { code, message: 'SECRET server text', request_id: 'r' } })
  const requested = []
  const hosts = new Set()
  page.on('request', (request) => { const url = request.url(); if (request.resourceType() === 'image') requested.push(url); if (/^https?:/.test(url)) hosts.add(new URL(url).host) })
  await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    return route.fulfill({ status: 200, headers: cors, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) })
  })
  await page.context().route(`${API}/**`, (route) => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    fake.calls.push(`${req.method()} ${path}`)
    if (path === '/api/v1/me') return respond(route, 200, { user_id: user.id, full_name: 'Người Thuê', phone: null, phone_sharing_consent_at: null, roles: fake.roles })
    if (path === '/api/v1/contracts') return respond(route, 200, { items: [], has_more: false })
    if (path === '/api/v1/rooms') {
      const q = url.searchParams
      fake.listQueries.push(q.toString())
      if (fake.rooms === 'error') return fail(route, 503, 'DEPENDENCY_UNAVAILABLE')
      const number = (key) => (q.get(key) === null ? null : Number(q.get(key)))
      const found = fake.rooms === 'empty' ? [] : rooms.filter((room) => (!q.get('province') || room.province === q.get('province'))
        && (number('min_rent_vnd') === null || room.rent_vnd >= number('min_rent_vnd')) && (number('max_rent_vnd') === null || room.rent_vnd <= number('max_rent_vnd'))
        && (number('min_area_m2') === null || Number(room.area_m2) >= number('min_area_m2')))
      const limit = Number(q.get('limit')), offset = Number(q.get('offset'))
      return respond(route, 200, { items: found.slice(offset, offset + limit), limit, offset, has_more: offset + limit < found.length })
    }
    const segs = path.replace('/api/v1/rooms/', '').split('/')
    const room = path.startsWith('/api/v1/rooms/') ? rooms.find((candidate) => candidate.listing_id === segs[0]) : undefined
    if (!room) return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
    if (segs.length === 1) return respond(route, 200, room)
    if (segs.length === 2 && segs[1] === 'images') return respond(route, 200, { listing_id: room.listing_id, items: imageLists[room.listing_id] ?? [] })
    if (segs.length === 4 && segs[2] === imageId(1)) return route.fulfill({ status: 200, headers: { ...cors, 'cache-control': 'no-store' }, contentType: 'image/png', body: PNG }).catch(() => {})
    return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
  })

  // ---- helpers ------------------------------------------------------------------------------------------------------
  const signIn = async () => {
    await page.goto(`${LIVE}/`)
    await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, session)
  }
  const waitPath = (path) => page.waitForFunction((expected) => location.pathname === expected, path)
  const homeCards = (n) => page.waitForFunction((expected) => document.querySelectorAll('.live-home__rooms article.home-room-card').length === expected, n)
  const openHome = async () => { await page.goto(`${LIVE}/home`); await homeCards(5) }
  const listSettled = () => page.waitForFunction(() => !document.querySelector('.safe-room .sn-status--loading') && !!document.querySelector('.safe-room__listing'))
  const lastQuery = () => Object.fromEntries(new URLSearchParams(fake.listQueries[fake.listQueries.length - 1]))
  const same = (a, b) => JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(b).sort())
  const navButton = (name) => page.getByRole('navigation', { name: 'Điều hướng chính' }).getByRole('button', { name })
  const results = []

  await signIn()
  await page.setViewportSize({ width: 390, height: 780 })

  // 1. The landing screen is still SafeRoom; "Trang chủ" is enabled there and opens /home.
  await page.goto(`${LIVE}/`)
  await waitPath('/safe-room')
  await listSettled()
  expect(await navButton('Trang chủ').isEnabled(), '"Trang chủ" is disabled on SafeRoom')
  await navButton('Trang chủ').click()
  await waitPath('/home')
  await homeCards(5)
  expect(await page.locator('main[aria-label="Trang chủ"]').count() === 1, 'the Home screen is not shown')

  // 2. The five newest public rooms from the API, with real thumbnails and honest fallbacks; no fixture anywhere.
  const homeQuery = fake.listQueries.map((q) => Object.fromEntries(new URLSearchParams(q))).filter((q) => q.limit === '5').pop()
  expect(homeQuery && same(homeQuery, { limit: '5', offset: '0', sort: 'newest' }), `home list query ${JSON.stringify(homeQuery)}`)
  await page.getByRole('heading', { level: 2, name: 'Phòng trọ mới đăng' }).waitFor()
  await page.waitForFunction(() => { const img = document.querySelector('.live-home__rooms article img'); return !!img && img.complete && img.naturalWidth > 0 })
  const cards = await page.evaluate(() => [...document.querySelectorAll('.live-home__rooms article.home-room-card')].map((el) => ({ text: el.innerText, img: el.querySelector('img')?.src ?? null, href: el.querySelector('a')?.getAttribute('href') })))
  expect(cards[0].img === `${API}/api/v1/rooms/${id(1)}/images/${imageId(1)}/content`, `first card image ${cards[0].img}`)
  expect(cards[1].text.includes('Chưa có ảnh phòng') && cards[1].img === null, 'card without photo metadata')
  expect(cards[2].text.includes('Ảnh chưa xem được') && cards[2].img === null, 'card with metadata only')
  const firstText = cards[0].text.replace(nbsp, ' ')
  for (const expected of [rooms[0].title, 'Quận mẫu 1 – Đà Nẵng', '17 m²', '2.000.000 đ / tháng']) expect(firstText.includes(expected), `first card does not show "${expected}": ${firstText}`)
  expect(cards.every((card, index) => card.href === `/rooms/${id(index + 1)}`), 'cards do not link to the real room pages in newest order')
  const homeText = await page.locator('main').innerText()
  for (const fixture of ['Phòng trọ nổi bật', 'Dữ liệu minh họa', 'Phòng gác lửng mẫu', '(mẫu)', 'Chính chủ', 'Xác minh CCCD', 'Gần tôi', 'Ở ghép', 'Ưu đãi SV']) expect(!homeText.includes(fixture), `real Home shows fixture or unsupported text "${fixture}"`)
  // Image requests only: in a dev server the preview screens' modules are still part of the module graph (never rendered here).
  expect(!requested.some((url) => /home-figma-[12]/.test(url)), 'a fixture room image was requested')
  expect(homeText.includes('AI RÀ SOÁT') && homeText.includes('Cẩm nang thuê trọ cho sinh viên'), 'the AI banner or the rental guide is missing')

  // 3. Refresh, back and forward keep working.
  await page.reload()
  await homeCards(5)
  expect(new URL(page.url()).pathname === '/home', 'refresh left /home')
  await navButton('SafeRoom').click()
  await waitPath('/safe-room')
  await page.goBack()
  await waitPath('/home')
  await homeCards(5)
  await page.goForward()
  await waitPath('/safe-room')
  await listSettled()

  // 4. Navigation between the five destinations.
  for (const [from, label] of [['/contracts', 'Trang chủ'], ['/account', 'Trang chủ']]) {
    await page.goto(`${LIVE}${from}`)
    await navButton(label).waitFor()
    expect(await navButton(label).isEnabled(), `"${label}" is disabled on ${from}`)
    await navButton(label).click()
    await waitPath('/home')
  }
  for (const [label, path] of [['Hợp đồng', '/contracts'], ['Tài khoản', '/account'], ['Rà soát AI', '/ai-review'], ['SafeRoom', '/safe-room']]) {
    await openHome()
    await navButton(label).click()
    await waitPath(path)
  }

  // 5. A card opens the real room page; Back (in-page and browser) returns to Home.
  await openHome()
  await page.locator('.live-home__rooms article a').nth(1).click()
  await waitPath(`/rooms/${id(2)}`)
  await page.getByRole('heading', { level: 2, name: rooms[1].title }).waitFor()
  await page.getByRole('button', { name: 'Quay lại' }).click()
  await waitPath('/home')
  await homeCards(5)
  await page.locator('.live-home__rooms article a').first().focus()
  await page.keyboard.press('Enter')
  await waitPath(`/rooms/${id(1)}`)
  await page.goBack()
  await waitPath('/home')
  await homeCards(5)

  // 6. Search: the typed province becomes SafeRoom's own province filter (visible, in the filter sheet, removable).
  const search = page.getByRole('search').getByLabel('Tìm phòng theo tỉnh/thành')
  expect(/đúng tên tỉnh\/thành/.test(await search.getAttribute('placeholder')) && /nhập đúng tên/.test(await search.getAttribute('aria-label')), 'the search box does not say it matches the exact province name')
  await search.fill('  Đà Nẵng ')
  await page.keyboard.press('Enter')
  await waitPath('/safe-room')
  await listSettled()
  expect(same(lastQuery(), { limit: '20', offset: '0', sort: 'newest', province: 'Đà Nẵng' }), `search query ${JSON.stringify(lastQuery())}`)
  expect((await page.locator('.safe-room__active-filters span').innerText()) === 'Đang lọc: Tỉnh/thành: Đà Nẵng', 'the applied filter is not visible on SafeRoom')
  expect(await page.locator('.room-card').count() === 6, 'filtered list')
  await page.getByRole('button', { name: 'Lọc', exact: true }).click()
  expect(await page.getByRole('dialog').getByLabel('Tỉnh / thành').inputValue() === 'Đà Nẵng', 'the filter sheet does not show the applied province')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Bỏ lọc' }).click()
  await page.waitForFunction(() => document.querySelectorAll('.room-card:not(.room-card--skeleton)').length === 12)
  expect(same(lastQuery(), { limit: '20', offset: '0', sort: 'newest' }) && await page.locator('.safe-room__active-filters').count() === 0, 'removing the filter')
  // An empty search opens SafeRoom without a filter; a Home filter does not come back after visiting another screen.
  await openHome()
  await page.getByRole('search').getByRole('button', { name: 'Tìm phòng' }).click()
  await waitPath('/safe-room')
  await listSettled()
  expect(same(lastQuery(), { limit: '20', offset: '0', sort: 'newest' }), `empty search query ${JSON.stringify(lastQuery())}`)
  await openHome()
  await search.fill('Hà Nội')
  await page.keyboard.press('Enter')
  await waitPath('/safe-room')
  await listSettled()
  await navButton('Hợp đồng').click()
  await waitPath('/contracts')
  await navButton('SafeRoom').click()
  await waitPath('/safe-room')
  await listSettled()
  expect(same(lastQuery(), { limit: '20', offset: '0', sort: 'newest' }), 'the Home filter was applied again after leaving SafeRoom')

  // 7. Every quick category opens SafeRoom with exactly its real filter, shown above the list.
  const categories = [
    ['Tất cả phòng', {}, null],
    ['Dưới 2 triệu', { max_rent_vnd: '2000000' }, 'Đang lọc: Giá đến 2.000.000 đ'],
    ['2 – 4 triệu', { min_rent_vnd: '2000000', max_rent_vnd: '4000000' }, 'Đang lọc: Giá từ 2.000.000 đ · Giá đến 4.000.000 đ'],
    ['Từ 4 triệu', { min_rent_vnd: '4000000' }, 'Đang lọc: Giá từ 4.000.000 đ'],
    ['Từ 25 m²', { min_area_m2: '25' }, 'Đang lọc: Diện tích từ 25 m²'],
  ]
  await openHome()
  const labels = await page.locator('.live-home__categories button').allInnerTexts()
  expect(JSON.stringify(labels.map((label) => label.trim())) === JSON.stringify(categories.map(([label]) => label)), `quick categories ${JSON.stringify(labels)}`)
  for (const [label, filters, visible] of categories) {
    await openHome()
    await page.locator('.live-home__categories').getByRole('button', { name: label, exact: true }).click()
    await waitPath('/safe-room')
    await listSettled()
    expect(same(lastQuery(), { limit: '20', offset: '0', sort: 'newest', ...filters }), `category "${label}" query ${JSON.stringify(lastQuery())}`)
    const shown = await page.locator('.safe-room__active-filters span').count() ? (await page.locator('.safe-room__active-filters span').innerText()).replace(nbsp, ' ') : null
    expect(shown === visible, `category "${label}" shows "${shown}"`)
  }

  // 8. Empty and error states keep the page usable.
  fake.rooms = 'empty'
  await page.goto(`${LIVE}/home`)
  await page.getByRole('status').filter({ hasText: 'Chưa có phòng nào được đăng' }).waitFor()
  fake.rooms = 'error'
  await page.goto(`${LIVE}/home`)
  const alert = page.getByRole('alert').filter({ hasText: 'Không tải được phòng mới đăng' })
  await alert.waitFor()
  expect(!(await alert.innerText()).includes('SECRET') && (await page.locator('main').innerText()).includes('AI RÀ SOÁT'), 'error state')
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0, 'error state overflows')
  fake.rooms = 'ok'
  await alert.getByRole('button', { name: 'Thử lại' }).click()
  await homeCards(5)

  // 9. Layout at the target widths.
  for (const width of [320, 360, 390, 430]) {
    await page.setViewportSize({ width, height: 780 })
    await openHome()
    await page.waitForFunction(() => { const img = document.querySelector('.live-home__rooms article img'); return !!img && img.complete && img.naturalWidth > 0 })
    const layout = await page.evaluate(() => ({
      overflow: document.documentElement.scrollWidth - innerWidth,
      outside: [...document.querySelectorAll('.live-home__rooms article, .live-home__categories button, .home-search')].filter((el) => { const r = el.getBoundingClientRect(); return r.left < -0.5 || r.right > innerWidth + 0.5 }).length,
      media: [...document.querySelectorAll('.live-home__media')].map((el) => Math.round(el.getBoundingClientRect().height)),
      fit: getComputedStyle(document.querySelector('.live-home__rooms article img')).objectFit,
    }))
    expect(layout.overflow <= 0, `${width}px: Home scrolls sideways by ${layout.overflow}px`)
    expect((width <= 350 || layout.outside === 0) && layout.media.every((height) => height === 105) && layout.fit === 'cover', `${width}px: Home layout ${JSON.stringify(layout)}`)
    results.push({ width, ok: true })
  }
  await page.setViewportSize({ width: 390, height: 780 })

  // 10. Nothing left the mocked origins; a landlord-only account never sees the tenant Home.
  const allowed = new Set([new URL(LIVE).host, new URL(SB).host, new URL(API).host])
  expect([...hosts].every((host) => allowed.has(host)), `requests left the mocked origins: ${[...hosts].join(', ')}`)
  fake.roles = ['landlord']
  const before = fake.listQueries.length
  await page.goto(`${LIVE}/home`)
  await waitPath('/landlord')
  expect(await page.locator('.home-page').count() === 0 && fake.listQueries.length === before, 'a landlord-only account reached the tenant Home')
  fake.roles = ['tenant']
  return { results, calls: fake.calls.length, hosts: [...hosts], note: 'MOCKED in-memory backend; not real backend evidence' }
}
