// Browser check for MS-3 (landlord listing editor, photos, submit, list, dashboard on a phone). Not part of `node --test`.
// MOCKED: every request is answered in the browser by an in-memory fake that enforces the documented backend rules (draft-only
// patch, submit -> pending_review, media 5 MiB / JPEG+PNG / one upload at a time, media_id attach, 503/429/409 modes). It is NOT
// evidence about the real backend. Nothing reaches Supabase or the backend. Start the dev server (placeholder public values):
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome   (or --browser=webkit) && playwright-cli run-code --filename=tests/browser/landlord-live.check.js
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`landlord-live: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'chu.tro@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

  // ---- in-memory fake backend ---------------------------------------------------------------------------------------
  let seq = 0
  const uuid = () => `00000000-0000-4000-8000-${String(++seq).padStart(12, '0')}`
  const fake = {
    roles: ['landlord'], listings: new Map(), media: new Map(), calls: [], contentAuth: [], uploadsByName: {}, flakyOnce: new Set(),
    mediaMode: 'on', listMode: 'ok', inflightUploads: 0, concurrencyViolations: 0, postBodies: [], patchBodies: [], conflictOnPatch: false,
  }
  const count = (prefix) => fake.calls.filter((call) => call.startsWith(prefix)).length
  const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==', 'base64')
  const JPG = Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0]), Buffer.alloc(64, 1)])
  const ALLOWED = ['title', 'description', 'address_line', 'province', 'district', 'ward', 'latitude', 'longitude', 'rent_vnd', 'deposit_vnd', 'area_m2', 'availability', 'available_from', 'amenities', 'images', 'costs']
  const respond = (route, status, body, extra = {}) => route.fulfill({ status, headers: { ...cors, ...extra }, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const fail = (route, status, code, extra) => respond(route, status, { error: { code, message: 'SECRET server text', request_id: 'r' } }, extra)
  const makeVersion = (body, number) => ({
    id: uuid(), version_number: number, status: 'draft', title: body.title, description: body.description ?? '', address_line: body.address_line, province: body.province,
    district: body.district ?? null, ward: null, latitude: null, longitude: null, rent_vnd: body.rent_vnd, deposit_vnd: body.deposit_vnd ?? null,
    area_m2: Number(body.area_m2).toFixed(2), availability: body.availability, available_from: null, amenities: body.amenities ?? [], rejection_reason: null, images: [], costs: body.costs ?? [],
  })
  const validContent = (body, full) => {
    if (Object.keys(body).some((key) => !ALLOWED.includes(key))) return false
    const text = (v) => typeof v === 'string' && v.trim().length >= 1 && v.length <= 200
    if (full && !(text(body.title) && text(body.address_line) && text(body.province) && text(body.availability))) return false
    if (full && !(Number.isInteger(body.rent_vnd) && body.rent_vnd >= 0 && Number(body.area_m2) > 0)) return false
    for (const key of ['title', 'address_line', 'province', 'availability']) if (key in body && !text(body[key])) return false
    if ('rent_vnd' in body && !(Number.isInteger(body.rent_vnd) && body.rent_vnd >= 0)) return false
    if ('area_m2' in body && !(Number(body.area_m2) > 0)) return false
    return true
  }
  const attach = (listing, version, images) => {
    const ready = fake.media.get(listing.id) ?? []
    for (const image of images) if (!ready.some((m) => m.file_id === image.media_id)) return false
    version.images = images.map((image) => ({ id: uuid(), media_id: image.media_id, display_order: image.display_order, alt_text: image.alt_text ?? null }))
    return true
  }
  const managed = (l) => ({ id: l.id, landlord_visibility: l.visibility, current_public_version_id: l.publicVersion, admin_blocked: l.blocked, created_at: l.created_at, versions: [...l.versions].reverse(), versions_has_more: false })
  const summary = (l) => { const v = l.versions[l.versions.length - 1]; return { id: l.id, landlord_visibility: l.visibility, current_public_version_id: l.publicVersion, admin_blocked: l.blocked, created_at: l.created_at, title: v?.title ?? null, latest_version_status: v?.status ?? null } }
  const seed = (title, status, over = {}) => {
    const l = { id: uuid(), visibility: 'visible', publicVersion: null, blocked: false, created_at: '2026-11-0' + (1 + (seq % 8)) + 'T01:00:00Z', versions: [], ...over }
    const v = makeVersion({ title, address_line: '1 Lê Lợi', province: 'Hà Nội', rent_vnd: 2000000, area_m2: '20', availability: 'available', description: 'Loại phòng: Căn hộ\n\nMô tả có sẵn' }, 1)
    v.status = status
    if (status === 'rejected') v.rejection_reason = 'Ảnh phòng chưa rõ ràng.'
    l.versions.push(v)
    fake.listings.set(l.id, l)
    return l
  }
  const multipart = (req) => {
    const buffer = req.postDataBuffer(), text = buffer.toString('latin1')
    const parts = text.split(/--[^\r\n]+/).filter((p) => /content-disposition/i.test(p))
    if (parts.length !== 1 || !/name="file"/i.test(parts[0])) return null
    const head = parts[0].indexOf('\r\n\r\n')
    const filename = /filename="([^"]*)"/.exec(parts[0])?.[1] ?? 'x'
    const body = Buffer.from(parts[0].slice(head + 4).replace(/\r\n$/, ''), 'latin1')
    let bytes = body
    // Playwright's WebKit does not expose file bytes of a multipart request to route handlers (the part arrives empty): fall back to the part's declared type there.
    const declared = /content-type:\s*([^\r\n]+)/i.exec(parts[0])?.[1]
    if (bytes.length === 0 && declared === 'image/png') bytes = PNG
    if (bytes.length === 0 && declared === 'image/jpeg') bytes = JPG
    return { filename, body: bytes }
  }

  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) }))
  await page.context().route(`${API}/**`, async (route) => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname, method = req.method()
    if (method === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    fake.calls.push(`${method} ${path}`)
    const auth = req.headers()['authorization']
    if (path === '/api/v1/me') return respond(route, 200, { user_id: user.id, full_name: 'Chủ Trọ', phone: null, phone_sharing_consent_at: null, roles: fake.roles })
    if (!path.startsWith('/api/v1/landlord/listings')) return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
    if (auth !== 'Bearer mock.token.value') return fail(route, 401, 'AUTHENTICATION_REQUIRED')
    if (!fake.roles.includes('landlord') || fake.listMode === '403') return fail(route, 403, 'FORBIDDEN')
    const segs = path.replace('/api/v1/landlord/listings', '').split('/').filter(Boolean)
    if (segs.length === 0 && method === 'GET') {
      if (fake.listMode === 'network') return route.abort('failed')
      const limit = Number(url.searchParams.get('limit')), offset = Number(url.searchParams.get('offset'))
      const all = [...fake.listings.values()].reverse()
      return respond(route, 200, { items: all.slice(offset, offset + limit).map(summary), limit, offset, has_more: offset + limit < all.length })
    }
    if (segs.length === 0 && method === 'POST') {
      await wait(120)
      const body = JSON.parse(req.postData() ?? '{}')
      fake.postBodies.push(body)
      if (!validContent(body, true)) return fail(route, 422, 'VALIDATION_ERROR')
      const l = { id: uuid(), visibility: 'visible', publicVersion: null, blocked: false, created_at: new Date().toISOString(), versions: [] }
      const v = makeVersion(body, 1)
      if (!attach(l, v, body.images ?? [])) return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
      l.versions.push(v)
      fake.listings.set(l.id, l)
      return respond(route, 201, managed(l))
    }
    const listing = fake.listings.get(segs[0])
    if (!listing) return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
    const latest = listing.versions[listing.versions.length - 1]
    if (segs.length === 1 && method === 'GET') return respond(route, 200, managed(listing))
    if (segs[1] === 'versions') {
      await wait(120)
      if (segs.length === 2 && method === 'POST') {
        const body = JSON.parse(req.postData() ?? '{}')
        fake.postBodies.push(body)
        if (!validContent(body, true)) return fail(route, 422, 'VALIDATION_ERROR')
        const v = makeVersion(body, latest.version_number + 1)
        if (!attach(listing, v, body.images ?? [])) return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
        listing.versions.push(v)
        return respond(route, 201, managed(listing))
      }
      const version = listing.versions.find((v) => v.id === segs[2])
      if (!version) return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
      if (segs.length === 3 && method === 'PATCH') {
        const body = JSON.parse(req.postData() ?? '{}')
        fake.patchBodies.push(body)
        if (version.status !== 'draft' || fake.conflictOnPatch) return fail(route, 409, 'INVALID_STATE')
        if (!validContent(body, false)) return fail(route, 422, 'VALIDATION_ERROR')
        const { images, ...rest } = body
        Object.assign(version, rest)
        if ('area_m2' in rest) version.area_m2 = Number(rest.area_m2).toFixed(2)
        if (images && !attach(listing, version, images)) return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
        return respond(route, 200, managed(listing))
      }
      if (segs.length === 4 && segs[3] === 'submit' && method === 'POST') {
        if (version.status !== 'draft') return fail(route, 409, 'INVALID_STATE')
        version.status = 'pending_review'
        return respond(route, 200, managed(listing))
      }
    }
    if (segs[1] === 'media') {
      if (fake.mediaMode === 'off') return fail(route, 503, 'FEATURE_NOT_ENABLED')
      const items = fake.media.get(listing.id) ?? []
      if (segs.length === 2 && method === 'GET') return respond(route, 200, { listing_id: listing.id, items, limit: 20, offset: 0, has_more: false })
      if (segs.length === 2 && method === 'POST') {
        fake.inflightUploads += 1
        try {
          if (fake.inflightUploads > 1) { fake.concurrencyViolations += 1; return fail(route, 429, 'RATE_LIMIT_EXCEEDED', { 'retry-after': '3' }) }
          await wait(150)
          if (fake.mediaMode === 'busy') return fail(route, 429, 'RATE_LIMIT_EXCEEDED', { 'retry-after': '3' })
          const part = multipart(req)
          if (!part) return fail(route, 415, 'UNSUPPORTED_MEDIA_TYPE')
          fake.uploadsByName[part.filename] = (fake.uploadsByName[part.filename] ?? 0) + 1
          if (part.body.length > 5 * 1024 * 1024) return fail(route, 413, 'FILE_TOO_LARGE')
          const type = part.body[0] === 0xff && part.body[1] === 0xd8 ? 'image/jpeg' : part.body[0] === 0x89 && part.body[1] === 0x50 ? 'image/png' : null
          if (!type) return fail(route, 415, 'UNSUPPORTED_MEDIA_TYPE')
          if (fake.flakyOnce.has(part.filename)) { fake.flakyOnce.delete(part.filename); return fail(route, 422, 'VALIDATION_ERROR') }
          const file = { file_id: uuid(), original_filename: part.filename, detected_content_type: type, size_bytes: part.body.length, upload_status: 'ready', created_at: new Date().toISOString(), bytes: part.body }
          fake.media.set(listing.id, [...items, file])
          const { bytes: _bytes, ...visible } = file
          return respond(route, 201, visible)
        } finally { fake.inflightUploads -= 1 }
      }
      if (segs.length === 4 && segs[3] === 'content' && method === 'GET') {
        fake.contentAuth.push(auth)
        const file = items.find((m) => m.file_id === segs[2])
        if (!file) return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
        return route.fulfill({ status: 200, headers: cors, contentType: file.detected_content_type, body: file.bytes }).catch(() => {})
      }
    }
    return fail(route, 404, 'RESOURCE_NOT_ACCESSIBLE')
  })

  // ---- helpers ------------------------------------------------------------------------------------------------------
  const signIn = async () => {
    await page.goto(`${LIVE}/`)
    await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, session)
  }
  const measure = () => page.evaluate(() => {
    const main = document.querySelector('main')
    const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden' }
    const controls = [...main.querySelectorAll('button, a[href], select, input:not([type=checkbox]):not([type=file]), textarea, label:has(input[type=checkbox])')].filter(visible)
    const small = controls.map((el) => ({ el, r: el.getBoundingClientRect() })).filter(({ r }) => r.width < 44 || r.height < 44)
      .map(({ el, r }) => `${(el.getAttribute('aria-label') || el.textContent || el.tagName).trim().slice(0, 24)} ${Math.round(r.width)}x${Math.round(r.height)}`)
    return { overflow: document.documentElement.scrollWidth - innerWidth, small }
  })
  const layoutOk = async (width, label) => {
    const m = await measure()
    expect(m.overflow <= 0, `${width}px ${label}: page scrolls sideways by ${m.overflow}px`)
    expect(m.small.length === 0, `${width}px ${label}: controls under 44px: ${m.small.join('; ')}`)
  }
  const fillValid = async () => {
    await page.getByLabel(/Tên tin đăng/).fill('Phòng trọ gần trường, có gác lửng và chỗ để xe máy rộng rãi cho sinh viên')
    await page.getByLabel(/Loại phòng/).selectOption('Phòng trọ')
    await page.getByLabel(/Diện tích/).fill('25.5')
    await page.getByLabel(/Tỉnh/).fill('Hà Nội')
    await page.getByLabel(/Địa chỉ cụ thể/).fill('12 Đường Rất Dài Của Thành Phố Để Kiểm Tra Xuống Dòng')
    await page.getByLabel(/Giá thuê/).fill('2500000')
  }
  const save = page.getByRole('button', { name: /^(Lưu nháp|Đang lưu…)$/ })
  const filePng = (name) => ({ name, mimeType: 'image/png', buffer: PNG })
  const fileJpg = (name) => ({ name, mimeType: 'image/jpeg', buffer: JPG })
  const results = []

  await signIn()
  await page.setViewportSize({ width: 390, height: 780 })

  // 1. Create a draft: one POST even on a double tap; the id goes in the URL.
  await page.goto(`${LIVE}/landlord/create-listing`)
  await page.getByLabel(/Tên tin đăng/).waitFor()
  expect((await page.locator('main').textContent()).includes('Tình trạng: Còn phòng'), 'availability line is not visible')
  expect(await page.getByRole('button', { name: 'Kiểm tra thông tin' }).count() === 0, 'old "Kiểm tra thông tin" button remains')
  await save.click() // empty form: errors, no request
  expect(count('POST /api/v1/landlord/listings') === 0, 'invalid draft was sent')
  // The app moves focus in a timer after React marked the fields (WebKit reads earlier than that): wait for it, bounded.
  await page.waitForFunction(() => document.activeElement?.getAttribute('aria-invalid') === 'true', null, { timeout: 3000 }).catch(() => {})
  const invalid = await page.evaluate(() => [...document.querySelectorAll('[aria-invalid="true"]')].map((el) => ({ described: (el.getAttribute('aria-describedby') || '').split(' ').some((id) => document.getElementById(id)?.textContent?.trim()), focused: el === document.activeElement })))
  expect(invalid.length >= 5 && invalid.every((f) => f.described), `invalid fields not described: ${JSON.stringify(invalid)}`)
  expect(invalid[0].focused, 'focus did not move to the first invalid field')
  await fillValid()
  await save.dblclick()
  await page.getByText('Đã lưu nháp.').waitFor()
  expect(count('POST /api/v1/landlord/listings') === 1, `double tap created ${count('POST /api/v1/landlord/listings')} listings`)
  const body = fake.postBodies[0]
  expect(!('costs' in body) && !('owner_id' in body) && !('role' in body) && body.availability === 'available' && body.province === 'Hà Nội', `unexpected create body ${JSON.stringify(Object.keys(body))}`)
  expect(body.description.startsWith('Loại phòng: Phòng trọ'), 'room type not in the first description line')
  await page.waitForFunction(() => /listing=[0-9a-f-]{36}/.test(location.search))
  const listingId = new URL(page.url()).searchParams.get('listing')
  expect(fake.listings.has(listingId), 'URL id is not the created listing')
  await layoutOk(390, 'editor after create')

  // 2. Reload restores the form from the server; saving again PATCHes, never POSTs again.
  await page.reload()
  await page.getByLabel(/Tên tin đăng/).waitFor()
  expect(await page.getByLabel(/Diện tích/).inputValue() === '25.5' && await page.getByLabel(/Loại phòng/).inputValue() === 'Phòng trọ', 'form not restored after reload')
  expect((await page.getByLabel(/Mô tả phòng/).inputValue()) === '', 'description shows the room type line')
  await page.getByLabel(/Tên tin đăng/).fill('Phòng trọ đã sửa tiêu đề')
  await save.click()
  await page.getByText('Đã lưu nháp.').waitFor()
  expect(count('PATCH ') === 1 && count('POST /api/v1/landlord/listings') === 1, 'edit did not PATCH exactly once or created another listing')
  expect(!fake.patchBodies[0].costs && !('images' in fake.patchBodies[0]), 'patch carries costs or images')

  // 3. Photos: sequential uploads, one fails then retry uploads only that one.
  fake.flakyOnce.add('flaky.jpg')
  await page.locator('input[type=file]').setInputFiles([filePng('ok.png'), fileJpg('flaky.jpg')])
  await page.getByText('Lỗi', { exact: true }).waitFor()
  await page.getByText('Đã tải lên', { exact: true }).waitFor()
  expect(fake.concurrencyViolations === 0, 'uploads overlapped')
  await page.getByRole('button', { name: 'Thử lại' }).click()
  await page.waitForFunction(() => document.querySelectorAll('figcaption').length === 2 && [...document.querySelectorAll('figcaption')].every((c) => c.textContent === 'Đã tải lên'))
  expect(fake.uploadsByName['ok.png'] === 1 && fake.uploadsByName['flaky.jpg'] === 2, `upload counts ${JSON.stringify(fake.uploadsByName)}`)
  await wait(300)
  const attached = fake.listings.get(listingId).versions[0].images
  expect(attached.length === 2 && attached.map((i) => i.display_order).join() === '0,1', `images not attached: ${JSON.stringify(attached)}`)
  // client-side rejects: wrong type and too large never reach the server
  const before = count('POST /api/v1/landlord/listings/' + listingId + '/media')
  await page.locator('input[type=file]').setInputFiles([{ name: 'a.gif', mimeType: 'image/gif', buffer: Buffer.from('GIF89a') }, { name: 'big.png', mimeType: 'image/png', buffer: Buffer.alloc(5 * 1024 * 1024 + 1, 0x89) }])
  await page.getByText(/chỉ nhận ảnh JPEG hoặc PNG/).waitFor()
  await page.getByText(/ảnh vượt quá 5 MB/).waitFor()
  expect(count('POST /api/v1/landlord/listings/' + listingId + '/media') === before, 'invalid files were uploaded')
  await layoutOk(390, 'editor with photos')

  // 4. Reload: persisted images load as blobs with the token.
  fake.contentAuth.length = 0
  await page.reload()
  await page.waitForFunction(() => document.querySelectorAll('figure img[src^="blob:"]').length === 2)
  expect(fake.contentAuth.length === 2 && fake.contentAuth.every((a) => a === 'Bearer mock.token.value'), `image fetches ${JSON.stringify(fake.contentAuth)}`)

  // 5. Submit: declaration required; one call on a double tap; then read only.
  const submit = page.getByRole('button', { name: /^(Gửi duyệt|Đang gửi…)$/ })
  await submit.click()
  expect(count('POST /api/v1/landlord/listings/' + listingId + '/versions/') === 0, 'submitted without the declaration')
  // The app moves focus in a timer after React marked the field: wait for it (bounded) instead of reading once.
  await page.waitForFunction(() => document.activeElement?.id === 'listing-declaration', null, { timeout: 3000 }).catch(() => {})
  expect(await page.evaluate(() => document.activeElement?.id) === 'listing-declaration', 'focus did not move to the declaration')
  await page.getByRole('checkbox', { name: /xác nhận thông tin/ }).check()
  await submit.dblclick()
  await page.getByText('Đã gửi tin để chờ duyệt. Tin chưa hiển thị công khai cho đến khi được duyệt.').waitFor()
  expect(fake.calls.filter((c) => c.endsWith('/submit')).length === 1, 'submit was called more than once')
  expect(await page.getByRole('button', { name: 'Lưu nháp' }).isDisabled() && await page.getByRole('button', { name: 'Gửi duyệt' }).isDisabled(), 'pending listing is still editable')
  expect(await page.getByLabel(/Tên tin đăng/).isDisabled(), 'pending listing inputs are enabled')
  expect(!(await page.locator('main').textContent()).includes('Đang hiển thị công khai'), 'submitted listing shows as public')
  await layoutOk(390, 'pending editor')

  // 6. List: the listing shows Chờ duyệt and Chưa hiển thị công khai; the card opens the editor.
  for (let i = 0; i < 25; i += 1) seed(`Tin số ${i + 1}`, 'draft')
  await page.getByRole('button', { name: 'Quay lại' }).click()
  await page.getByRole('heading', { level: 1, name: 'Danh sách phòng' }).waitFor()
  await page.getByRole('button', { name: 'Tải thêm' }).waitFor()
  expect(await page.locator('.landlord-room-card--button').count() === 20, 'first page is not 20 cards')
  expect(await page.getByText('Bộ lọc chỉ áp dụng cho các tin đã tải').count() === 1, 'client-filter note missing with more pages')
  await page.getByRole('button', { name: 'Tải thêm' }).click()
  await page.waitForFunction(() => document.querySelectorAll('.landlord-room-card--button').length === 26)
  expect(await page.getByRole('button', { name: 'Tải thêm' }).count() === 0, 'load more still shown on the last page')
  await page.getByRole('button', { name: 'Chờ duyệt', exact: true }).click()
  const card = page.locator('.landlord-room-card--button')
  expect(await card.count() === 1, 'pending tab does not filter')
  expect((await card.textContent()).includes('Chờ duyệt') && (await card.textContent()).includes('Chưa hiển thị công khai'), `card text: ${await card.textContent()}`)
  await layoutOk(390, 'rooms list')
  await card.click()
  await page.getByLabel(/Tên tin đăng/).waitFor()
  expect(new URL(page.url()).searchParams.get('listing') === listingId, 'card did not open its listing')
  expect(await page.getByLabel(/Tên tin đăng/).isDisabled(), 'pending listing opened as editable')

  // 7. Rejected listing: reason shown; saving creates a NEW version (no PATCH on the rejected one).
  const rejected = seed('Tin bị từ chối', 'rejected')
  await page.goto(`${LIVE}/landlord/create-listing?listing=${rejected.id}`)
  await page.getByText('Lý do từ chối: Ảnh phòng chưa rõ ràng.').waitFor()
  expect(await page.getByLabel(/Loại phòng/).inputValue() === 'Căn hộ', 'room type not parsed from the stored description')
  const patchBefore = count('PATCH ')
  await page.getByLabel(/Tên tin đăng/).fill('Tin đã sửa sau khi bị từ chối')
  await save.click()
  await page.getByText('Đã tạo phiên bản nháp mới.').waitFor()
  expect(count('PATCH ') === patchBefore && fake.calls.filter((c) => c === `POST /api/v1/landlord/listings/${rejected.id}/versions`).length === 1, 'rejected listing was patched or no new version created')
  expect(rejected.versions.length === 2 && rejected.versions[1].status === 'draft' && rejected.versions[0].status === 'rejected', 'versions are wrong after reopening')
  await page.getByRole('checkbox', { name: /xác nhận thông tin/ }).check()
  await page.getByRole('button', { name: 'Gửi duyệt' }).click()
  await page.getByText(/Đã gửi tin để chờ duyệt/).waitFor()
  expect(rejected.versions[1].status === 'pending_review', 'new version was not submitted')

  // 8. 409: a status change on the server is reported, not hidden.
  const stale = seed('Tin xung đột', 'draft')
  await page.goto(`${LIVE}/landlord/create-listing?listing=${stale.id}`)
  await page.getByLabel(/Tên tin đăng/).fill('Đổi tên')
  fake.conflictOnPatch = true
  await save.click()
  await page.getByText('Tin đăng đã thay đổi trạng thái, vui lòng tải lại.').waitFor()
  fake.conflictOnPatch = false
  await save.click() // the failed save left unsaved changes (the leave guard is correct); saving them clears it
  await page.getByText('Đã lưu nháp.').waitFor()

  // 9. Media off (503): the note appears, the button is disabled, save and submit still work.
  fake.mediaMode = 'off'
  await page.goto(`${LIVE}/landlord/create-listing`)
  await fillValid()
  await page.locator('input[type=file]').setInputFiles([filePng('a.png')])
  await page.getByText('Máy chủ chưa bật tính năng ảnh phòng. Bạn vẫn có thể lưu và gửi tin không có ảnh.').waitFor()
  expect(await page.getByRole('button', { name: 'Thêm ảnh phòng' }).isDisabled(), 'add photo is still enabled with the feature off')
  expect(await page.locator('figure').count() === 0, 'failed uploads stay in the list')
  await page.getByRole('checkbox', { name: /xác nhận thông tin/ }).check()
  await page.getByRole('button', { name: 'Gửi duyệt' }).click()
  await page.getByText(/Đã gửi tin để chờ duyệt/).waitFor()
  await layoutOk(390, 'media off')
  fake.mediaMode = 'on'

  // 10. 429 shows Retry-After and keeps the rest pending (a reload resets the session flag from step 9).
  await page.goto(`${LIVE}/landlord/create-listing`)
  await fillValid()
  fake.mediaMode = 'busy'
  await page.locator('input[type=file]').setInputFiles([filePng('b1.png'), filePng('b2.png')])
  await page.getByText(/Máy chủ đang bận, thử lại sau 3 giây/).waitFor()
  expect(fake.uploadsByName['b2.png'] === undefined, 'queue continued after 429')
  fake.mediaMode = 'on'
  await page.getByRole('button', { name: 'Thử lại' }).click()
  await page.waitForFunction(() => [...document.querySelectorAll('figcaption')].filter((c) => c.textContent === 'Đã tải lên').length === 2)
  await wait(600) // the PATCH that attaches the images follows the last upload; leaving earlier would (rightly) ask first

  // 11. Unknown listing id, 403 and a lost connection.
  await page.goto(`${LIVE}/landlord/create-listing?listing=${uuid()}`)
  await page.getByText('Không tìm thấy tin đăng', { exact: false }).first().waitFor()
  await page.getByRole('button', { name: 'Về danh sách phòng' }).click()
  await page.getByRole('heading', { level: 1, name: 'Danh sách phòng' }).waitFor()
  fake.listMode = '403'
  await page.reload()
  await page.getByRole('alert').filter({ hasText: 'Tài khoản chưa có quyền Chủ trọ.' }).waitFor()
  fake.listMode = 'network'
  await page.reload()
  await page.getByRole('alert').filter({ hasText: 'Không kết nối được tới máy chủ' }).waitFor()
  fake.listMode = 'ok'
  await page.getByRole('button', { name: 'Thử lại' }).click()
  await page.locator('.landlord-room-card--button').first().waitFor()

  // 12. Dashboard counts from the first page.
  await page.goto(`${LIVE}/landlord`)
  await page.getByRole('heading', { name: 'Tổng quan tin đăng' }).waitFor()
  const stats = await page.locator('.landlord-dashboard__stat-card').allTextContents()
  expect(stats.length === 4 && /Nháp/.test(stats[0]) && /^Nháp\d{2,}/.test(stats[0].replace(/\s/g, '')), `dashboard counts: ${stats.join('|')}`)
  expect(!(await page.locator('main').textContent()).includes('chưa được kết nối'), 'dashboard still says not connected')

  // 13. Layout at the target widths on the editor, the list and the dashboard.
  for (const width of [320, 360, 390, 430]) {
    await page.setViewportSize({ width, height: 780 })
    for (const path of ['/landlord', '/landlord/rooms', `/landlord/create-listing?listing=${listingId}`]) {
      await page.goto(`${LIVE}${path}`)
      await page.getByRole('heading', { level: 1 }).first().waitFor({ timeout: 8000 }).catch(async (error) => {
        throw new Error(`${width}px ${path}: no heading; at ${page.url()}: ${(await page.locator('body').innerText()).slice(0, 200)} (${error.message.split('\n')[0]})`)
      })
      await page.waitForFunction(() => !document.querySelector('.sn-status--loading'))
      await layoutOk(width, path.split('?')[0])
    }
    results.push({ width, ok: true })
  }
  return { results, calls: fake.calls.length, note: 'MOCKED in-memory backend; not real backend evidence' }
}
