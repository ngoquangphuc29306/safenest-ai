// Browser check for MS-2 (tenant marketplace: paged SafeRoom list, real photos, room detail, contact). Not part of `node --test`.
// MOCKED: Supabase auth and every API request are answered in the browser by an in-memory fake (rooms, image lists, image bytes,
// contact). It is NOT evidence about the real backend; nothing reaches Supabase, the backend or any other host.
// Start the dev server (placeholder public values), then run in Chromium and WebKit:
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome   (or --browser=webkit) && playwright-cli run-code --filename=tests/browser/tenant-live.check.js
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`tenant-live: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'nguoi.thue@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
  const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==', 'base64')
  const JPG = Buffer.from('/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA=', 'base64')
  const PHONE = '+84901234567'

  // ---- in-memory fake backend ---------------------------------------------------------------------------------------
  const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
  const imageId = (n) => `00000000-0000-4000-9000-${String(n).padStart(12, '0')}`
  const contentPath = (listing, image) => `/api/v1/rooms/${listing}/images/${image}/content`
  const TOTAL = 45
  const makeRoom = (n) => ({
    listing_id: id(n), title: `Phòng số ${n} gần trường đại học, có ban công và chỗ để xe máy rộng rãi`, description: `Mô tả phòng ${n}`,
    province: n % 9 === 0 ? 'Hà Nội' : 'Đà Nẵng', district: `Quận mẫu ${n}`, rent_vnd: 2000000 + ((n * 137) % 37) * 100000, deposit_vnd: 1000000,
    area_m2: '25.50', availability: 'available', available_from: null, amenities: [], published_at: '2026-11-05T03:00:00Z', images: [], costs: [],
  })
  const rooms = Array.from({ length: TOTAL }, (_unused, index) => makeRoom(index + 1))
  // Room 1: two real photos and every detail field. 2: no photo. 3: legacy metadata only. 4: file missing. 5: hostile addresses.
  Object.assign(rooms[0], {
    description: 'Loại phòng: Căn hộ\n\nDòng một của mô tả.\nDòng hai của mô tả.', deposit_vnd: null, available_from: '2026-12-01',
    amenities: ['Wi-Fi', 'Máy lạnh', 'Ban công riêng'], images: [{ display_order: 0, alt_text: 'Phòng khách' }, { display_order: 1, alt_text: null }],
    costs: [
      { cost_type: 'Điện', disclosure_status: 'specified', amount_vnd: 3500, billing_period: 'kWh', notes: 'Theo công tơ riêng' },
      { cost_type: 'Nước', disclosure_status: 'unknown', amount_vnd: null, billing_period: null, notes: null },
      { cost_type: 'Phí gửi xe', disclosure_status: 'not_applicable', amount_vnd: null, billing_period: null, notes: null },
    ],
  })
  for (const n of [3, 4, 5]) rooms[n - 1].images = [{ display_order: 0, alt_text: null }]
  const imageLists = {
    [id(1)]: [
      { image_id: imageId(2), display_order: 1, alt_text: null, content_url: contentPath(id(1), imageId(2)) },
      { image_id: imageId(1), display_order: 0, alt_text: 'Phòng khách', content_url: contentPath(id(1), imageId(1)) },
    ],
    [id(3)]: [],
    [id(4)]: [{ image_id: imageId(4), display_order: 0, alt_text: null, content_url: contentPath(id(4), imageId(4)) }],
    [id(5)]: [
      { image_id: imageId(5), display_order: 0, alt_text: null, content_url: 'https://evil.example/x.png' },
      { image_id: imageId(6), display_order: 1, alt_text: null, content_url: contentPath(id(1), imageId(1)) },
    ],
  }
  const imageBytes = { [imageId(1)]: ['image/png', PNG], [imageId(2)]: ['image/jpeg', JPG] }
  const fake = { roles: ['tenant'], media: 'on', contact: 'ok', contactDelay: 0, delayBySort: {}, calls: [], listQueries: [], contactAuth: [] }
  const count = (prefix) => fake.calls.filter((call) => call.startsWith(prefix)).length
  const respond = (route, status, body, extra = {}) => route.fulfill({ status, headers: { ...cors, ...extra }, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const fail = (route, status, code, extra) => respond(route, status, { error: { code, message: 'SECRET server text', request_id: 'r' } }, extra)

  const hosts = new Set()
  page.on('request', (request) => { const url = request.url(); if (/^https?:/.test(url)) hosts.add(new URL(url).host) })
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
    if (path === '/api/v1/me') return respond(route, 200, { user_id: user.id, full_name: 'Người Thuê', phone: null, phone_sharing_consent_at: null, roles: fake.roles })
    if (path === '/api/v1/rooms') {
      const q = url.searchParams
      fake.listQueries.push(q.toString())
      const sort = q.get('sort') ?? 'newest'
      if (fake.delayBySort[sort]) await wait(fake.delayBySort[sort])
      let found = rooms.filter((room) => !q.get('province') || room.province === q.get('province'))
      if (sort === 'rent_asc') found = [...found].sort((a, b) => a.rent_vnd - b.rent_vnd)
      if (sort === 'rent_desc') found = [...found].sort((a, b) => b.rent_vnd - a.rent_vnd)
      const limit = Number(q.get('limit')), offset = Number(q.get('offset'))
      return respond(route, 200, { items: found.slice(offset, offset + limit), limit, offset, has_more: offset + limit < found.length })
    }
    const segs = path.replace('/api/v1/rooms/', '').split('/')
    const room = path.startsWith('/api/v1/rooms/') ? rooms.find((candidate) => candidate.listing_id === segs[0]) : undefined
    if (!room) return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
    if (segs.length === 1) return respond(route, 200, room)
    if (segs[1] === 'images') {
      if (fake.media === 'off') return fail(route, 503, 'FEATURE_NOT_ENABLED')
      if (fake.media === 'network') return route.abort('failed')
      if (segs.length === 2) return respond(route, 200, { listing_id: room.listing_id, items: imageLists[room.listing_id] ?? [] })
      const bytes = imageBytes[segs[2]]
      if (segs.length === 4 && segs[3] === 'content' && bytes) return route.fulfill({ status: 200, headers: { ...cors, 'cache-control': 'no-store', 'x-content-type-options': 'nosniff' }, contentType: bytes[0], body: bytes[1] }).catch(() => {})
      return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
    }
    if (segs.length === 2 && segs[1] === 'contact') {
      fake.contactAuth.push(req.headers()['authorization'])
      if (fake.contactDelay) await wait(fake.contactDelay)
      if (req.headers()['authorization'] !== 'Bearer mock.token.value' || fake.contact === '401') return fail(route, 401, 'AUTHENTICATION_REQUIRED')
      if (fake.contact === '404') return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
      if (fake.contact === '429') return fail(route, 429, 'RATE_LIMIT_EXCEEDED', { 'retry-after': '90' })
      if (fake.contact === '503') return fail(route, 503, 'DEPENDENCY_UNAVAILABLE')
      if (fake.contact === 'network') return route.abort('failed')
      return respond(route, 200, { listing_id: room.listing_id, phone: PHONE })
    }
    return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
  })

  // ---- helpers ------------------------------------------------------------------------------------------------------
  const signIn = async () => {
    await page.goto(`${LIVE}/`)
    await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, session)
  }
  const pathNow = () => new URL(page.url()).pathname
  const waitPath = (path) => page.waitForFunction((expected) => location.pathname === expected, path)
  const card = (n) => page.locator(`article[aria-labelledby="room-${id(n)}-title"]`)
  const cardCount = (n) => page.waitForFunction((expected) => document.querySelectorAll('.room-card:not(.room-card--skeleton)').length === expected, n)
  const openList = async () => { await page.goto(`${LIVE}/safe-room`); await cardCount(20) }
  const listQuery = (index) => new URLSearchParams(fake.listQueries[index])
  const cardNote = async (n, text) => {
    await card(n).scrollIntoViewIfNeeded()
    await card(n).getByText(text, { exact: true }).waitFor({ timeout: 8000 }).catch(async () => { throw new Error(`tenant-live: card ${n} does not say "${text}": ${await card(n).locator('.room-card__media').innerText()}`) })
    expect(await card(n).locator('img').count() === 0, `card ${n} shows an image next to "${text}"`)
  }
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  const results = []

  await signIn()
  await page.setViewportSize({ width: 390, height: 780 })

  // 1. First page of 20, honest count, one list request.
  await openList()
  expect((await page.locator('.safe-room__count').textContent()) === 'Đang hiển thị 20 phòng · còn nữa', `count text: ${await page.locator('.safe-room__count').textContent()}`)
  const first = listQuery(fake.listQueries.length - 1)
  expect(first.get('limit') === '20' && first.get('offset') === '0' && first.get('sort') === 'newest', `first page query ${first}`)
  expect(!(await page.locator('main').innerText()).includes('đường dẫn công khai'), 'the old placeholder text is still shown')

  // 2. Photos: a real thumbnail, and one honest text per fallback.
  await page.waitForFunction((title) => { const img = document.querySelector(`article[aria-labelledby="${title}"] img`); return !!img && img.complete && img.naturalWidth > 0 }, `room-${id(1)}-title`)
  const thumb = await card(1).locator('img').evaluate((img) => ({ src: img.src, alt: img.alt, loading: img.loading, decoding: img.decoding, fit: getComputedStyle(img).objectFit }))
  expect(thumb.src === `${API}${contentPath(id(1), imageId(1))}`, `thumbnail is not the first image by display_order: ${thumb.src}`)
  expect(thumb.alt === 'Phòng khách' && thumb.loading === 'lazy' && thumb.decoding === 'async' && thumb.fit === 'cover', `thumbnail attributes ${JSON.stringify(thumb)}`)
  await cardNote(2, 'Chưa có ảnh phòng')
  await cardNote(3, 'Ảnh chưa xem được')
  await cardNote(4, 'Không tải được ảnh') // list ok, the file answers 404
  await cardNote(5, 'Không tải được ảnh') // only hostile addresses: none is used
  expect(count(`GET /api/v1/rooms/${id(2)}/images`) === 0 && count(`GET /api/v1/rooms/${id(6)}/images`) === 0, 'a room without image metadata requested its image list')
  expect(count(`GET /api/v1/rooms/${id(1)}/images`) <= 2, 'the image list of one room was requested repeatedly') // 2 = StrictMode remount in dev

  // 3. Favourite is a separate control: it does not open the room.
  await card(1).scrollIntoViewIfNeeded()
  await card(1).locator('.room-card__favorite').click()
  expect((await card(1).locator('.room-card__favorite').getAttribute('aria-pressed')) === 'true' && pathNow() === '/safe-room', 'favourite opened the room or did not toggle')
  expect(await page.locator('.room-card button a, .room-card a button, .room-card button button').count() === 0, 'interactive controls are nested')

  // 4. "Tải thêm" appends pages until the end.
  const more = page.getByRole('button', { name: 'Tải thêm' })
  await more.click()
  await cardCount(40)
  expect(listQuery(fake.listQueries.length - 1).get('offset') === '20', 'second page offset')
  await more.click()
  await cardCount(45)
  expect(await more.count() === 0, '"Tải thêm" still shown on the last page')
  expect((await page.locator('.safe-room__count').textContent()) === 'Đang hiển thị 45 phòng', 'count on the last page')

  // 5. Sort and filter start again from the first page; a slow earlier answer never replaces the newer one.
  const sortSelect = page.getByLabel('Sắp xếp phòng')
  fake.delayBySort.rent_desc = 700
  await sortSelect.selectOption('rent_desc')
  await sortSelect.selectOption('rent_asc')
  await cardCount(20)
  const cheapest = [...rooms].sort((a, b) => a.rent_vnd - b.rent_vnd)[0].listing_id
  const firstCard = () => page.evaluate(() => document.querySelector('.room-card:not(.room-card--skeleton)')?.getAttribute('aria-labelledby'))
  expect(await firstCard() === `room-${cheapest}-title`, 'rent_asc did not start from the first page')
  await wait(900) // the delayed rent_desc answer (if it was not aborted) would have arrived by now
  expect(await firstCard() === `room-${cheapest}-title` && await page.locator('.room-card').count() === 20, 'a stale answer replaced the newer list')
  fake.delayBySort = {}
  const lastSort = listQuery(fake.listQueries.length - 1)
  expect(lastSort.get('sort') === 'rent_asc' && lastSort.get('offset') === '0', `sort query ${lastSort}`)
  await page.getByRole('button', { name: 'Lọc', exact: true }).click()
  await page.getByRole('dialog').getByLabel('Tỉnh / thành').fill('Hà Nội')
  await page.getByRole('dialog').getByRole('button', { name: 'Áp dụng' }).click()
  await cardCount(5)
  const filtered = listQuery(fake.listQueries.length - 1)
  expect(filtered.get('province') === 'Hà Nội' && filtered.get('offset') === '0' && filtered.get('sort') === 'rent_asc', `filter query ${filtered}`)
  expect(await more.count() === 0 && (await page.locator('.safe-room__count').textContent()) === 'Đang hiển thị 5 phòng', 'filtered list state')
  await page.getByRole('button', { name: 'Lọc', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Xóa lọc' }).click()
  await cardCount(20)
  await sortSelect.selectOption('newest')
  await cardCount(20)
  await page.waitForFunction((title) => document.querySelector('.room-card:not(.room-card--skeleton)')?.getAttribute('aria-labelledby') === title, `room-${id(1)}-title`)

  // 6. Open a room from the second page, come back: same rooms, same place, no new list request.
  await more.click()
  await cardCount(40)
  await card(30).scrollIntoViewIfNeeded()
  const before = await page.evaluate(() => document.querySelector('.safe-room__listing').scrollTop)
  expect(before > 500, `list did not scroll (${before})`)
  const listRequests = fake.listQueries.length
  await card(30).getByRole('link').click()
  await waitPath(`/rooms/${id(30)}`)
  await page.getByRole('heading', { level: 2, name: rooms[29].title }).waitFor()
  await page.getByText('Chưa có ảnh phòng', { exact: true }).waitFor()
  expect(count(`GET /api/v1/rooms/${id(30)}/images`) === 0, 'detail of a room without photos requested the image list')
  await page.goBack()
  await waitPath('/safe-room')
  await cardCount(40)
  const after = await page.evaluate(() => document.querySelector('.safe-room__listing').scrollTop)
  expect(Math.abs(after - before) <= 4, `scroll position not restored (${before} -> ${after})`)
  expect(fake.listQueries.length === listRequests, 'coming back requested the list again')

  // 7. Detail of room 1 (opened with the keyboard): gallery and facts, nothing invented.
  await page.evaluate(() => { document.querySelector('.safe-room__listing').scrollTop = 0 })
  await card(1).getByRole('link').focus()
  await page.keyboard.press('Enter')
  await waitPath(`/rooms/${id(1)}`)
  await page.getByRole('heading', { level: 2, name: rooms[0].title }).waitFor()
  await page.waitForFunction(() => { const imgs = [...document.querySelectorAll('.live-room__slide img')]; return imgs.length === 2 && imgs[0].complete && imgs[0].naturalWidth > 0 })
  const slides = await page.evaluate(() => [...document.querySelectorAll('.live-room__slide img')].map((img) => ({ src: img.src, fit: getComputedStyle(img).objectFit })))
  expect(slides[0].src.endsWith(`${imageId(1)}/content`) && slides[1].src.endsWith(`${imageId(2)}/content`) && slides.every((s) => s.fit === 'cover'), `gallery order/fit ${JSON.stringify(slides)}`)
  const next = page.getByRole('button', { name: 'Ảnh sau' })
  await next.focus()
  await page.keyboard.press('Enter')
  await page.getByText('Ảnh 2 / 2').waitFor()
  await page.waitForFunction(() => { const img = document.querySelectorAll('.live-room__slide img')[1]; return !!img && img.complete && img.naturalWidth > 0 })
  expect(await next.isDisabled(), '"Ảnh sau" is enabled on the last photo')
  await page.getByRole('button', { name: 'Ảnh trước' }).click()
  await page.getByText('Ảnh 1 / 2').waitFor()
  const text = (await page.locator('main').innerText()).replace(new RegExp(String.fromCharCode(160), 'g'), ' ')
  const rent = `${new Intl.NumberFormat('vi-VN').format(rooms[0].rent_vnd)} đ / tháng`.replace(new RegExp(String.fromCharCode(160), 'g'), ' ')
  for (const expected of [rent, 'Quận mẫu 1, Đà Nẵng', '25.5 m²', 'Còn phòng', '01/12/2026', 'Căn hộ', '05/11/2026', '3.500 đ / kWh', 'Theo công tơ riêng', 'Không áp dụng', 'Dòng một của mô tả.', 'Wi-Fi', 'Máy lạnh', 'Ban công riêng'])
    expect(text.includes(expected), `detail does not show "${expected}"`)
  const facts = await page.evaluate(() => Object.fromEntries([...document.querySelectorAll('.live-room__facts > div')].map((row) => [row.querySelector('dt').textContent, row.querySelector('dd').textContent])))
  expect(facts['Tiền cọc'] === 'Chưa công bố' && facts['Nước'] === 'Chưa công bố' && facts['Loại phòng'] === 'Căn hộ', `facts ${JSON.stringify(facts)}`)
  const description = await page.locator('.live-room__description').evaluate((el) => ({ text: el.textContent, space: getComputedStyle(el).whiteSpace }))
  expect(description.text === 'Dòng một của mô tả.\nDòng hai của mô tả.' && description.space.startsWith('pre'), `description ${JSON.stringify(description)}`)
  const chips = await page.evaluate(() => [...document.querySelectorAll('.live-room__chips li')].map((li) => [li.textContent, !!li.querySelector('svg')]))
  expect(JSON.stringify(chips) === JSON.stringify([['Wi-Fi', true], ['Máy lạnh', false], ['Ban công riêng', false]]), `amenity chips ${JSON.stringify(chips)}`)
  for (const invented of ['xác minh', 'Chủ nhà', 'người ở', 'Dữ liệu mẫu', PHONE]) expect(!text.includes(invented), `detail shows "${invented}"`)
  expect(count(`GET /api/v1/rooms/${id(1)}/contact`) === 0, 'contact was requested before the tap')

  // 8. Refresh keeps the room; the in-page back button returns to the list (history) or opens it (direct visit).
  await page.reload()
  await page.getByRole('heading', { level: 2, name: rooms[0].title }).waitFor()
  await page.getByRole('button', { name: 'Quay lại' }).click()
  await waitPath('/safe-room')
  await cardCount(20)
  await page.goto(`${LIVE}/rooms/${id(2).toUpperCase()}`) // direct visit; an upper-case id is the same room
  await page.getByRole('heading', { level: 2, name: rooms[1].title }).waitFor()
  await page.getByRole('button', { name: 'Quay lại' }).click()
  await waitPath('/safe-room')
  await cardCount(20)

  // 9. Unknown and malformed ids: the not-found state, and nothing malformed is ever requested.
  await page.goto(`${LIVE}/rooms/${id(999)}`)
  await page.getByRole('heading', { name: 'Phòng không còn được đăng công khai' }).waitFor()
  await page.getByRole('button', { name: 'Về danh sách phòng' }).click()
  await waitPath('/safe-room')
  const callsBefore = fake.calls.length
  await page.goto(`${LIVE}/rooms/khong-phai-uuid`)
  await page.getByRole('heading', { name: 'Phòng không còn được đăng công khai' }).waitFor()
  expect(!fake.calls.slice(callsBefore).some((call) => call.includes('khong-phai-uuid')), `a malformed id reached the API: ${fake.calls.slice(callsBefore).join(', ')}`)

  // 10. Contact: one request on a double tap, with the session token; the number stays in the component only.
  const detail = async (n) => { await page.goto(`${LIVE}/rooms/${id(n)}`); await page.getByRole('heading', { level: 2, name: rooms[n - 1].title }).waitFor() }
  const contactButton = page.getByRole('button', { name: /^(Xem số điện thoại chủ trọ|Đang lấy số điện thoại…)$/ })
  await detail(1)
  expect((await page.locator('main').innerText()).includes('Số điện thoại chỉ hiển thị khi chủ trọ đã đồng ý chia sẻ.'), 'consent note missing')
  fake.contactDelay = 300
  await contactButton.dblclick()
  await page.getByText(PHONE, { exact: true }).waitFor()
  fake.contactDelay = 0
  expect(count(`GET /api/v1/rooms/${id(1)}/contact`) === 1, `double tap made ${count(`GET /api/v1/rooms/${id(1)}/contact`)} contact requests`)
  expect(fake.contactAuth.length === 1 && fake.contactAuth[0] === 'Bearer mock.token.value', 'contact request did not carry the session token')
  expect((await page.getByRole('link', { name: 'Gọi' }).getAttribute('href')) === `tel:${PHONE}`, 'tel link')
  await page.getByRole('button', { name: 'Sao chép số' }).click()
  await page.locator('.live-room__contact [role="status"]').waitFor()
  const leaked = await page.evaluate((phone) => [location.href, JSON.stringify(localStorage), JSON.stringify(sessionStorage), JSON.stringify(history.state)].some((value) => value.includes(phone) || value.includes(phone.slice(1))), PHONE)
  expect(!leaked, 'the phone number reached the URL, storage or history state')
  await page.goBack().catch(() => {})
  await page.goto(`${LIVE}/rooms/${id(2)}`)
  await page.getByRole('heading', { level: 2, name: rooms[1].title }).waitFor()
  expect(!(await page.locator('main').innerText()).includes(PHONE) && await contactButton.count() === 1, 'another room shows the previous number')
  // A slow answer that arrives after the person left is dropped.
  fake.contactDelay = 600
  await contactButton.click()
  await page.getByRole('button', { name: 'Quay lại' }).click()
  await waitPath('/safe-room')
  await wait(900)
  fake.contactDelay = 0
  expect(!(await page.locator('body').innerText()).includes(PHONE), 'a late contact answer was shown after leaving the room')
  const refusals = [
    ['404', 'Chủ trọ chưa chia sẻ số điện thoại hoặc tin không còn công khai.'],
    ['429', 'Bạn đã xem quá nhiều số liên hệ. Thử lại sau 2 phút.'],
    ['401', 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.'],
    ['503', 'Máy chủ tạm thời không khả dụng. Vui lòng thử lại sau ít phút.'],
    ['network', 'Không kết nối được tới máy chủ. Hãy kiểm tra mạng rồi thử lại.'],
  ]
  await detail(1)
  for (const [mode, message] of refusals) {
    fake.contact = mode
    await contactButton.click()
    await page.getByRole('alert').filter({ hasText: message }).waitFor({ timeout: 8000 }).catch(async () => { throw new Error(`tenant-live: contact ${mode} does not say "${message}": ${await page.locator('.live-room__contact').innerText()}`) })
    const shown = await page.locator('.live-room__contact').innerText()
    expect(!shown.includes('SECRET') && !shown.includes(PHONE) && await contactButton.isEnabled(), `contact ${mode}: server text, a number, or a stuck button`)
  }
  fake.contact = 'ok'
  await contactButton.click() // the same button works again after a refusal
  await page.getByText(PHONE, { exact: true }).waitFor()

  // 11. Photos switched off on the server (503) and a failed image list: said as such, on the card and in the gallery.
  fake.media = 'off'
  const imageCalls = fake.calls.filter((call) => call.endsWith('/images')).length
  await openList()
  await cardNote(1, 'Ảnh phòng chưa được bật trên máy chủ')
  await cardNote(3, 'Ảnh phòng chưa được bật trên máy chủ')
  await cardNote(2, 'Chưa có ảnh phòng')
  expect(fake.calls.filter((call) => call.endsWith('/images')).length - imageCalls <= 8, 'image lists kept being requested after FEATURE_NOT_ENABLED')
  await detail(1)
  await page.locator('.live-room__gallery').getByText('Ảnh phòng chưa được bật trên máy chủ', { exact: true }).waitFor()
  fake.media = 'network'
  await openList()
  await cardNote(1, 'Không tải được ảnh')
  fake.media = 'on'

  // 12. Layout at the target widths: list and detail.
  for (const width of [320, 360, 390, 430]) {
    await page.setViewportSize({ width, height: 780 })
    await openList()
    await page.waitForFunction((title) => { const img = document.querySelector(`article[aria-labelledby="${title}"] img`); return !!img && img.complete && img.naturalWidth > 0 }, `room-${id(1)}-title`)
    expect(await overflow() <= 0, `${width}px list: page scrolls sideways by ${await overflow()}px`)
    const cards = await page.evaluate(() => [...document.querySelectorAll('.room-card')].slice(0, 5).map((el) => { const c = el.getBoundingClientRect(), m = el.querySelector('.room-card__media').getBoundingClientRect(); return { inside: c.left >= 0 && c.right <= innerWidth + 0.5, ratio: m.width / m.height } }))
    expect(cards.every((c) => c.inside && Math.abs(c.ratio - 3.2) < 0.05), `${width}px list: cards ${JSON.stringify(cards)}`)
    await detail(1)
    await page.waitForFunction(() => { const img = document.querySelector('.live-room__slide img'); return !!img && img.complete && img.naturalWidth > 0 })
    await contactButton.click()
    await page.getByText(PHONE, { exact: true }).waitFor()
    expect(await overflow() <= 0, `${width}px detail: page scrolls sideways by ${await overflow()}px`)
    const layout = await page.evaluate(() => {
      const row = document.querySelector('.live-room__slides').getBoundingClientRect()
      const slide = document.querySelector('.live-room__slide').getBoundingClientRect()
      const small = [...document.querySelectorAll('.live-room button, .live-room a')].map((el) => [el, el.getBoundingClientRect()]).filter(([, r]) => r.width > 0 && (r.width < 44 || r.height < 44))
        .map(([el, r]) => `${(el.getAttribute('aria-label') || el.textContent).trim().slice(0, 20)} ${Math.round(r.width)}x${Math.round(r.height)}`)
      return { slideFits: Math.abs(slide.width - row.width) < 1 && row.right <= innerWidth, ratio: slide.width / slide.height, small }
    })
    expect(layout.slideFits && Math.abs(layout.ratio - 4 / 3) < 0.02, `${width}px detail: gallery ${JSON.stringify(layout)}`)
    expect(layout.small.length === 0, `${width}px detail: controls under 44px: ${layout.small.join('; ')}`)
    results.push({ width, ok: true })
  }
  await page.setViewportSize({ width: 390, height: 780 })

  // 13. Hostile image addresses were never used, and nothing left the mocked origins.
  const sources = await page.evaluate(() => [...document.querySelectorAll('img')].map((img) => img.src))
  expect(!sources.some((src) => src.includes('evil')), 'a hostile image address is used')
  const allowed = new Set([new URL(LIVE).host, new URL(SB).host, new URL(API).host])
  expect([...hosts].every((host) => allowed.has(host)), `requests left the mocked origins: ${[...hosts].join(', ')}`)

  // 14. Roles and sessions: a landlord-only account and a signed-out visitor never see the room page.
  fake.roles = ['landlord']
  await page.goto(`${LIVE}/rooms/${id(1)}`)
  await waitPath('/landlord')
  expect(await page.locator('.live-room').count() === 0, 'a landlord-only account sees the tenant room page')
  fake.roles = ['tenant']
  await page.evaluate(() => localStorage.clear())
  const roomCalls = count(`GET /api/v1/rooms/${id(1)}`)
  await page.goto(`${LIVE}/rooms/${id(1)}`)
  await page.getByRole('button', { name: /Đăng nhập/ }).first().waitFor()
  expect(pathNow() === '/' && await page.locator('.live-room').count() === 0 && count(`GET /api/v1/rooms/${id(1)}`) === roomCalls, 'a signed-out visitor reached the room page')
  return { results, calls: fake.calls.length, hosts: [...hosts], note: 'MOCKED in-memory backend; not real backend evidence' }
}
