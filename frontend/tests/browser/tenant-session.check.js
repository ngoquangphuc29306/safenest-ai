// Browser check for MS-2 session safety on the tenant room page: LOGOUT after a phone was shown, SESSION EXPIRY (401 on the contact
// call) and SWITCHING ACCOUNT (a second person must not see the first person's phone or favourites). Not part of `node --test`.
// MOCKED: Supabase auth and every API request are answered in the browser by an in-memory fake keyed by the bearer token. It is NOT
// evidence about the real backend; nothing reaches Supabase, the backend or any other host. Dev server, then Chromium and WebKit:
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli -s=<name> open --browser=chrome   (or --browser=webkit) && playwright-cli -s=<name> run-code --filename=tests/browser/tenant-session.check.js
async page => {
  let at = 'start' // the last step reached: a timeout inside waitForFunction otherwise says nothing about where
  try { return await (async () => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`tenant-session: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const mkUser = (n, email) => ({ id: `00000000-0000-4000-8000-0000000000a${n}`, aud: 'authenticated', role: 'authenticated', email, user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' })
  const people = {
    A: { user: mkUser(1, 'nguoi.thue.a@example.invalid'), token: 'mock.token.A', phone: '+84901111111' },
    B: { user: mkUser(2, 'nguoi.thue.b@example.invalid'), token: 'mock.token.B', phone: '+84902222222' },
  }
  const sessionOf = (who) => ({ access_token: people[who].token, token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: `mock-refresh-${who}`, user: people[who].user })
  const whoOf = (req) => Object.keys(people).find((key) => req.headers()['authorization'] === `Bearer ${people[key].token}`)
  const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
  const rooms = [1, 2, 3].map((n) => ({
    listing_id: id(n), title: `Phòng mẫu số ${n} gần trường đại học`, description: `Mô tả ${n}`, province: 'Đà Nẵng', district: `Quận mẫu ${n}`, rent_vnd: 2000000 + n * 100000,
    deposit_vnd: null, area_m2: '20.00', availability: 'available', available_from: null, amenities: [], published_at: '2026-11-05T03:00:00Z', images: [], costs: [],
  }))
  const fake = { contact: 'ok', calls: [], contactAuth: [], loginAs: 'B', imageLists: {} }
  const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
  const imageId = (n) => `00000000-0000-4000-9000-${String(n).padStart(12, '0')}`
  const imageList = (listing, ns) => ns.map((n, index) => ({ image_id: imageId(n), display_order: index, alt_text: null, content_url: `/api/v1/rooms/${listing}/images/${imageId(n)}/content` }))
  const count = (prefix) => fake.calls.filter((call) => call.startsWith(prefix)).length
  const respond = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const fail = (route, status, code) => respond(route, status, { error: { code, message: 'SECRET server text', request_id: 'r' } })

  const hosts = new Set()
  page.on('request', (request) => { const url = request.url(); if (/^https?:/.test(url)) hosts.add(new URL(url).host) })
  await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => {
    const req = route.request(), url = req.url()
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (url.includes('/logout')) return route.fulfill({ status: 204, headers: cors })
    if (url.includes('grant_type=password')) return respond(route, 200, sessionOf(fake.loginAs))
    const who = whoOf(req) ?? fake.loginAs
    return respond(route, 200, url.includes('/user') ? people[who].user : sessionOf(who))
  })
  await page.context().route(`${API}/**`, (route) => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    fake.calls.push(`${req.method()} ${path}`)
    const who = whoOf(req)
    if (path === '/api/v1/me') return who ? respond(route, 200, { user_id: people[who].user.id, full_name: 'Người Thuê', phone: null, phone_sharing_consent_at: null, roles: ['tenant'] }) : fail(route, 401, 'AUTHENTICATION_REQUIRED')
    if (path === '/api/v1/rooms') return respond(route, 200, { items: rooms, limit: 20, offset: 0, has_more: false })
    const segs = path.replace('/api/v1/rooms/', '').split('/')
    const room = rooms.find((candidate) => candidate.listing_id === segs[0])
    if (!room) return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
    if (segs.length === 1) return respond(route, 200, room)
    if (segs[1] === 'images') {
      if (segs.length === 2) { fake.calls.push(`LIST ${room.listing_id}`); return respond(route, 200, { listing_id: room.listing_id, items: fake.imageLists[room.listing_id] ?? [] }) }
      const live = (fake.imageLists[room.listing_id] ?? []).some((item) => item.image_id === segs[2])
      return live && segs[3] === 'content' ? route.fulfill({ status: 200, headers: cors, contentType: 'image/png', body: PNG }).catch(() => {}) : fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
    }
    if (segs[1] === 'contact') {
      fake.contactAuth.push(req.headers()['authorization'])
      if (!who || fake.contact === '401') return fail(route, 401, 'AUTHENTICATION_REQUIRED')
      return respond(route, 200, { listing_id: room.listing_id, phone: people[who].phone })
    }
    return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
  })

  const waitPath = (path) => page.waitForFunction((expected) => location.pathname === expected, path)
  const bodyText = () => page.locator('body').innerText()
  const navButton = (name) => page.getByRole('navigation', { name: 'Điều hướng chính' }).getByRole('button', { name })
  const storageDump = () => page.evaluate(() => JSON.stringify([localStorage, sessionStorage, history.state, location.href]))
  const contactButton = page.getByRole('button', { name: 'Xem số điện thoại chủ trọ' })
  const signInStorage = async (who) => {
    at = 'signInStorage ' + who
    await page.goto(`${LIVE}/`)
    await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, sessionOf(who))
  }
  const openRoomFromList = async (n) => {
    at = 'openRoomFromList ' + n
    await page.waitForFunction(() => document.querySelectorAll('.room-card:not(.room-card--skeleton)').length === 3)
    await page.locator(`article[aria-labelledby="room-${id(n)}-title"]`).getByRole('link').click()
    await waitPath(`/rooms/${id(n)}`)
    await page.getByRole('heading', { level: 2, name: rooms[n - 1].title }).waitFor()
  }
  const signInForm = async (who) => {
    at = 'signInForm ' + who
    fake.loginAs = who
    await page.getByRole('button', { name: /Đăng nhập/ }).first().click()
    await page.locator('#login-username').fill(people[who].user.email)
    await page.locator('#login-password').fill('mat-khau-gia-lap')
    await page.locator('form').getByRole('button', { name: 'Đăng nhập' }).click()
    await waitPath('/safe-room')
  }
  const signOutFromAccount = async () => {
    at = 'signOutFromAccount'
    await navButton('Tài khoản').click()
    await waitPath('/account')
    await page.getByRole('button', { name: 'Đăng xuất tài khoản' }).click()
    await page.waitForFunction(() => !localStorage.getItem('sb-sbmock-auth-token'), null, { timeout: 5000 })
    await page.waitForFunction(() => !document.querySelector('main[aria-label="Tài khoản"]'))
  }
  const results = []
  await page.setViewportSize({ width: 390, height: 780 })

  at = 'step1'
  // 1. Person A shows a phone, then signs out from the account screen (no page reload anywhere).
  await signInStorage('A')
  at = 'goto safe-room'
  await page.goto(`${LIVE}/safe-room`)
  await page.waitForFunction(() => document.querySelectorAll('.room-card:not(.room-card--skeleton)').length === 3)
  at = 'favourite'
  await page.locator(`article[aria-labelledby="room-${id(1)}-title"] .room-card__favorite`).click() // A's state that B must never see
  await openRoomFromList(1)
  at = 'contact click'
  await contactButton.click()
  at = 'phone A shown'
  await page.getByText(people.A.phone, { exact: true }).waitFor()
  expect(count(`GET /api/v1/rooms/${id(1)}/contact`) === 1 && fake.contactAuth[0] === `Bearer ${people.A.token}`, 'A: one contact request with A\'s token')
  await page.getByRole('button', { name: 'Quay lại' }).click()
  await waitPath('/safe-room')
  await signOutFromAccount()
  expect(!(await bodyText()).includes(people.A.phone), 'A\'s phone is visible after sign-out')
  // Back to the room page that showed the phone: signed out, so no phone, no contact button and no new request for it.
  at = 'goBack'
  const callsBeforeBack = fake.calls.length
  await page.goBack().catch(() => {})
  await page.goBack().catch(() => {})
  await page.waitForFunction(() => !document.querySelector('.live-room__contact') && !document.querySelector('main[aria-label="Tài khoản"]'), null, { timeout: 5000 })
  const afterBack = await bodyText()
  expect(!afterBack.includes(people.A.phone) && !afterBack.includes('Xem số điện thoại chủ trọ'), 'after sign-out + Back the room page shows the phone or the contact button')
  expect(!fake.calls.slice(callsBeforeBack).some((call) => call.endsWith('/contact')), `sign-out + Back re-fetched the phone: ${fake.calls.slice(callsBeforeBack).join(', ')}`)
  const dump = await storageDump()
  expect(!dump.includes(people.A.phone) && !dump.includes(people.A.token), 'phone or A\'s token left in storage/URL/history after sign-out')
  results.push('logout ok')

  at = 'step2'
  // 2. Switching account: B signs in through the form (no reload after sign-in); nothing of A is visible.
  await page.goto(`${LIVE}/`)
  await signInForm('B')
  await page.waitForFunction(() => document.querySelectorAll('.room-card:not(.room-card--skeleton)').length === 3)
  const favouritesOfB = await page.locator('.room-card__favorite').evaluateAll((els) => els.map((el) => el.getAttribute('aria-pressed')))
  await openRoomFromList(1)
  expect(await contactButton.count() === 1 && !(await bodyText()).includes(people.A.phone), 'B sees A\'s phone or no contact button on the same room')
  at = 'contact click'
  await contactButton.click()
  at = 'phone B shown'
  await page.getByText(people.B.phone, { exact: true }).waitFor()
  expect(fake.contactAuth.at(-1) === `Bearer ${people.B.token}` && !(await bodyText()).includes(people.A.phone), 'B\'s contact call did not carry B\'s token, or A\'s phone is shown')
  expect(!(await storageDump()).includes(people.A.phone), 'A\'s phone is in B\'s storage')
  await page.getByRole('button', { name: 'Quay lại' }).click()
  await waitPath('/safe-room')
  const favouritesAfter = await page.locator('.room-card__favorite').evaluateAll((els) => els.map((el) => el.getAttribute('aria-pressed')))
  expect(favouritesOfB.length === 3 && favouritesOfB.every((v) => v === 'false') && favouritesAfter.every((v) => v === 'false'), `B sees A's favourite: ${JSON.stringify({ favouritesOfB, favouritesAfter })}`)
  // B signs out in the same page and A signs in by form: A must not see B's phone on the same room.
  await signOutFromAccount()
  await signInForm('A')
  await openRoomFromList(1)
  expect(await contactButton.count() === 1 && !(await bodyText()).includes(people.B.phone), 'A (second sign-in) sees B\'s phone')
  results.push('switch ok')

  at = 'step3'
  // 3. Session expiry: the contact call answers 401 after a phone was shown on another room: expiry text, no phone at all.
  at = 'contact click'
  await contactButton.click()
  at = 'phone A shown'
  await page.getByText(people.A.phone, { exact: true }).waitFor()
  await page.getByRole('button', { name: 'Quay lại' }).click()
  await waitPath('/safe-room')
  await openRoomFromList(2)
  fake.contact = '401'
  at = 'contact click'
  await contactButton.click()
  await page.getByRole('alert').filter({ hasText: 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.' }).waitFor({ timeout: 8000 })
  const shown = await bodyText()
  expect(!shown.includes(people.A.phone) && !shown.includes('SECRET') && await contactButton.isEnabled(), 'expiry: a phone, server text or a stuck button')
  expect(await page.getByRole('link', { name: 'Gọi' }).count() === 0, 'expiry: a call link is shown')
  results.push('expiry ok')

  at = 'step4'
  // (a) A session lost on the room page (not by the person): login screen with the expiry notice; signing in again lands on the normal screen.
  fake.contact = 'ok'
  await signInStorage('A')
  await page.goto(`${LIVE}/safe-room`)
  await openRoomFromList(3)
  at = 'lose session'
  await page.evaluate(() => { const channel = new BroadcastChannel('sb-sbmock-auth-token'); channel.postMessage({ event: 'SIGNED_OUT', session: null }); channel.close() })
  await page.getByRole('status').filter({ hasText: 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.' }).waitFor({ timeout: 8000 })
  expect(await page.locator('#login-username').count() === 1, 'lost session: the login form is not shown')
  at = 'sign in again'
  fake.loginAs = 'A'
  await page.locator('#login-username').fill(people.A.user.email)
  await page.locator('#login-password').fill('mat-khau-gia-lap')
  await page.locator('form').getByRole('button', { name: 'Đăng nhập' }).click()
  await page.waitForFunction(() => document.querySelectorAll('.room-card:not(.room-card--skeleton)').length === 3, null, { timeout: 8000 })
  const afterLoss = await bodyText()
  expect(!new URL(page.url()).pathname.startsWith('/rooms/') && !afterLoss.includes('Phòng không còn được đăng công khai'), `re-login after a lost session landed on ${page.url()} / room-gone text`)
  results.push('session loss ok')

  at = 'step5'
  // (b) Home's filter is single-use and belongs to one user.
  const chip = () => page.locator('.safe-room__active-filters')
  await navButton('Trang chủ').click()
  await waitPath('/home')
  await page.locator('.live-home__categories button', { hasText: 'Dưới 2 triệu' }).click()
  await waitPath('/safe-room')
  await chip().getByText('Đang lọc: Giá đến 2.000.000 đ').waitFor()
  await page.goBack()
  await waitPath('/home')
  await navButton('SafeRoom').click()
  await waitPath('/safe-room')
  await page.waitForFunction(() => document.querySelectorAll('.room-card:not(.room-card--skeleton)').length === 3)
  expect(await chip().count() === 0, 'Home filter chip came back after Back + bottom-nav SafeRoom')
  await navButton('Trang chủ').click()
  await waitPath('/home')
  await page.locator('.live-home__categories button', { hasText: 'Dưới 2 triệu' }).click()
  await chip().getByText('Đang lọc: Giá đến 2.000.000 đ').waitFor()
  await signOutFromAccount()
  await signInForm('B')
  await page.waitForFunction(() => document.querySelectorAll('.room-card:not(.room-card--skeleton)').length === 3)
  expect(await chip().count() === 0, 'A\'s Home filter chip is shown to B')
  results.push('home filter ok')

  at = 'step6'
  // (c) The room reports 3 new photos after 2 were cached: the page must ask for the list again and show only the 3 new ones.
  rooms[2].images = [0, 1].map((order) => ({ display_order: order, alt_text: null }))
  fake.imageLists[id(3)] = imageList(id(3), [101, 102])
  await page.goto(`${LIVE}/safe-room`)
  await openRoomFromList(3)
  const slidesOk = (ids) => page.waitForFunction((expectedIds) => { const imgs = [...document.querySelectorAll('.live-room__slide img')]; return imgs.length === expectedIds.length && imgs.every((img, i) => img.src.includes(expectedIds[i]) && img.complete && img.naturalWidth > 0) }, ids, { timeout: 8000 })
  await slidesOk([imageId(101), imageId(102)])
  await page.getByRole('button', { name: 'Quay lại' }).click()
  await waitPath('/safe-room')
  rooms[2].images = [0, 1, 2].map((order) => ({ display_order: order, alt_text: null }))
  fake.imageLists[id(3)] = imageList(id(3), [201, 202, 203])
  const listCalls = count(`LIST ${id(3)}`)
  await openRoomFromList(3)
  await slidesOk([imageId(201), imageId(202), imageId(203)])
  expect(count(`LIST ${id(3)}`) > listCalls, 'the image list of the changed room was not requested again')
  expect(!(await bodyText()).includes('Không tải được ảnh'), 'the room page shows the image fallback')
  results.push('stale image cache ok')

  const allowed = new Set(['localhost:5182', 'sbmock.localhost:54321', 'apimock.localhost:8000'])
  expect([...hosts].every((host) => allowed.has(host)), `requests left the mocked origins: ${[...hosts].join(', ')}`)
  return { results, calls: fake.calls.length, hosts: [...hosts], note: 'MOCKED in-memory backend; not real backend evidence' }
  })() } catch (failure) { throw new Error(`tenant-session: stopped at "${at}" on ${page.url()}: ${String(failure.message).split('\n')[0]}`) }
}
