// Browser regression check for Task 6 (contract upload, cancel/retry and review status on a phone). Not part of `node --test`.
// Signed-in production flow with EVERY request mocked in the browser: a synthetic Supabase session and synthetic API answers;
// nothing reaches Supabase or the backend. Start the dev server with placeholder public values (no real .env is read):
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome && playwright-cli run-code --filename=tests/browser/contract-review-flow.check.js
// Set globalThis.FLOW_URL to use another origin. Throws on the first failed expectation; returns a summary per width.
async page => {
  const APP = globalThis.FLOW_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`contract-review-flow: ${message}`) }
  // Focus moves in React effects after the DOM change a locator waits for (and WebKit does not focus a clicked button), so a
  // single activeElement read can run too early: poll until the condition holds or the time limit passes.
  // kind 'is': the focused element's text or aria-label equals value; kind 'not-body': focus is on some element.
  const focusSettles = (kind, value) => page.waitForFunction(([k, v]) => {
    const el = document.activeElement
    if (!el) return false
    return k === 'is' ? el.textContent?.trim() === v || el.getAttribute('aria-label') === v : el.tagName !== 'BODY'
  }, [kind, value], { timeout: 3000, polling: 50 }).then(() => true, () => false)
  const focusedText = (text) => focusSettles('is', text)
  const describeFocus = () => page.evaluate(() => ({ tag: document.activeElement?.tagName, text: document.activeElement?.textContent?.trim().slice(0, 30) }))
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'tenant@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const CID = '11111111-1111-4111-8111-111111111111', RID = '22222222-2222-4222-8222-222222222222'
  const mock = { upload: 'ok', create: 'ok', hold: false, review: null }
  const calls = { upload: 0, create: 0, keys: [] }
  let release = () => {}
  let releaseCreate = () => {}

  const json = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) }))
  await page.context().route(`${API}/**`, async (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (path === '/api/v1/me') return json(route, 200, { user_id: user.id, full_name: 'Người thuê mẫu', phone: null, phone_sharing_consent_at: null, roles: ['tenant'] })
    if (path === '/api/v1/contracts' && req.method() === 'POST') {
      calls.upload += 1
      if (mock.delay) await new Promise((resolve) => setTimeout(resolve, mock.delay))
      if (mock.hold) await new Promise((resolve) => { release = resolve })
      if (mock.upload === 'error') return json(route, 503, { error: { code: 'SERVICE_UNAVAILABLE', message: 'x' } })
      return json(route, 201, { contract_id: CID, original_filename: 'hop-dong.pdf', detected_content_type: 'application/pdf', size_bytes: 2048 })
    }
    if (path === `/api/v1/contracts/${CID}/reviews`) {
      calls.create += 1
      calls.keys.push(req.headers()['idempotency-key'])
      if (mock.holdCreate) await new Promise((resolve) => { releaseCreate = resolve })
      if (mock.create === 'error') return json(route, 503, { error: { code: 'SERVICE_UNAVAILABLE', message: 'x' } })
      return json(route, 202, { review_id: RID, contract_id: CID, status: 'queued' })
    }
    if (path.startsWith('/api/v1/reviews/')) return json(route, 200, mock.review)
    return json(route, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
  })
  await page.goto(`${APP}/`)
  await page.evaluate((value) => localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)), session)
  const fixtures = await page.evaluate(async () => {
    const module = await import('/src/features/contract-review/devPreviewData.ts')
    return Object.fromEntries(module.devScenarios.map((scenario) => [scenario.id, scenario.review]))
  })
  const dto = (id) => ({ ...fixtures[id], review_id: RID, contract_id: CID })
  const pdf = { name: 'Hợp đồng thuê phòng trọ số 12 đường Nguyễn Văn Cừ quận 5 có chữ ký hai bên.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 mock') }
  const pick = (file) => page.locator('input[type=file]').first().setInputFiles(file)
  const start = () => page.getByRole('button', { name: 'Bắt đầu rà soát' })
  // D-2: every upload in the real flow needs the data acknowledgement; choosing a new file clears it.
  const acknowledge = () => page.locator('.data-notice input[type=checkbox]').check()

  // Layout facts of the visible screen: overflow, the screen's width, undersized controls and text, glyphs used as icons.
  const measure = () => page.evaluate(() => {
    const main = document.querySelector('main')
    const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden' }
    const controls = [...main.querySelectorAll('button, a[href], label:has(input[type=file]), label:has(input[type=checkbox])')].filter(visible)
    const small = controls.map((el) => ({ el, r: el.getBoundingClientRect() })).filter(({ r }) => r.width < 44 || r.height < 44)
      .map(({ el, r }) => `${(el.getAttribute('aria-label') || el.textContent).trim().slice(0, 30)} ${Math.round(r.width)}x${Math.round(r.height)}`)
    const texts = [...main.querySelectorAll('p, li, h2, span, strong, label, button, a')].filter((el) => visible(el) && [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))
    const tiny = texts.filter((el) => parseFloat(getComputedStyle(el).fontSize) < 12).map((el) => `${el.textContent.trim().slice(0, 25)} ${getComputedStyle(el).fontSize}`)
    const glyphs = controls.filter((el) => /[×◉▣▮●→]/.test(el.textContent)).map((el) => el.textContent.trim().slice(0, 20))
    return { overflow: document.documentElement.scrollWidth - innerWidth, mainWidth: main.getBoundingClientRect().width, small, tiny, glyphs }
  })
  const bodySize = (selector) => page.locator(selector).first().evaluate((el) => parseFloat(getComputedStyle(el).fontSize))

  const results = []
  for (const width of [320, 360, 375, 390, 430]) {
    await page.setViewportSize({ width, height: 780 })
    mock.upload = 'ok'; mock.hold = false
    await page.goto(`${APP}/ai-review`)
    await page.getByRole('heading', { level: 1, name: 'Rà soát hợp đồng bằng AI' }).waitFor()

    // 1. Empty screen: phone-wide, readable, every control at least 44 x 44, the AI disclaimer and limits visible.
    let m = await measure()
    expect(m.overflow <= 0, `${width}px: page scrolls sideways by ${m.overflow}px`)
    expect(m.mainWidth >= width - 1, `${width}px: screen is ${m.mainWidth}px wide, not the phone width`)
    expect(m.small.length === 0, `${width}px: controls under 44px: ${m.small.join('; ')}`)
    expect(m.tiny.length === 0, `${width}px: text under 12px: ${m.tiny.join('; ')}`)
    expect(await bodySize('.contract-review__intro p') >= 16, `${width}px: intro text under 16px`)
    const intro = await page.locator('main').textContent()
    for (const fact of ['không thay thế tư vấn pháp lý', 'PDF, JPG', 'PNG', '20 MiB'])
      expect(intro.includes(fact), `${width}px: "${fact}" missing on the upload screen`)
    expect(await start().isDisabled(), `${width}px: start enabled without a file`)

    // 2. Invalid file: announced, nothing selected, start stays disabled.
    await pick({ name: 'ghi-chu.txt', mimeType: 'text/plain', buffer: Buffer.from('x') })
    await page.getByRole('alert').filter({ hasText: 'PDF, JPG hoặc PNG' }).waitFor()
    expect(await start().isDisabled(), `${width}px: start enabled after an invalid file`)

    // 3. Valid file: the full name is readable (wraps, not cut to one line), removal is named, consent copy says what happens.
    await pick(pdf)
    m = await measure()
    expect(m.small.length === 0 && m.glyphs.length === 0, `${width}px: selected-file controls ${m.small.join('; ')} ${m.glyphs.join('; ')}`)
    const name = page.locator('.contract-review__file-details strong')
    expect(await name.evaluate((el) => el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().height > 22), `${width}px: file name is cut to one line`)
    expect(await page.getByRole('button', { name: 'Xóa tệp đã chọn' }).count() === 1, `${width}px: remove control not named`)
    expect(/tải lên bảo mật/.test(await page.locator('main').textContent()), `${width}px: upload consent copy missing`)

    // 3b. Without the acknowledgement Start is disabled (spec 5.G) and a hint next to the checkbox says why; ticking enables it.
    const uploadsBefore = calls.upload
    expect(await start().isDisabled(), `${width}px: start enabled before the acknowledgement`)
    expect(await page.locator('.data-notice').getByText('Tích ô xác nhận để bắt đầu.').count() === 1, `${width}px: no hint for the disabled start`)
    await start().click({ force: true }).catch(() => {})
    await page.waitForTimeout(100)
    expect(calls.upload === uploadsBefore, `${width}px: uploaded without the acknowledgement`)
    await acknowledge()
    expect(!(await start().isDisabled()), `${width}px: start still disabled after ticking`)
    expect(await page.locator('.data-notice').getByText('Tích ô xác nhận để bắt đầu.').count() === 0, `${width}px: hint stays after ticking`)

    // 4. Cancel during upload: aborts before a review is created; the file stays selected, start works again.
    mock.hold = true
    const created = calls.create
    await start().click()
    const cancel = page.getByRole('button', { name: 'Hủy tải lên' })
    await cancel.waitFor()
    expect(await cancel.evaluate((el) => el.getBoundingClientRect().height >= 44), `${width}px: cancel under 44px`)
    expect(await page.getByRole('status').filter({ hasText: 'Đang tải hợp đồng lên' }).count() === 1, `${width}px: upload step not announced`)
    expect(await focusedText('Hủy tải lên'), `${width}px: focus did not move to cancel after start (${JSON.stringify(await describeFocus())})`)
    await page.waitForTimeout(650) // taps within 600 ms of the button appearing are ignored (double-tap guard)
    await cancel.click()
    await page.getByRole('status').filter({ hasText: 'Đã dừng tải lên' }).waitFor()
    expect(await focusedText('Bắt đầu rà soát'), `${width}px: focus did not return to start after cancel (${JSON.stringify(await describeFocus())})`)
    mock.hold = false; release()
    await page.waitForTimeout(300)
    expect(calls.create === created, `${width}px: a review was created after cancelling`)
    expect(await page.locator('.contract-review__file-details strong').count() === 1, `${width}px: file lost after cancel`)
    expect(!(await start().isDisabled()), `${width}px: start disabled after cancel`)

    // 5. Upload failure: an alert with a retry that sends the same file again.
    mock.upload = 'error'
    await start().click()
    await page.getByRole('alert').filter({ hasText: 'không khả dụng' }).waitFor()
    const retry = page.getByRole('button', { name: 'Thử lại' })
    expect(await retry.count() === 1, `${width}px: no "Thử lại" after a failed upload`)
    const uploads = calls.upload
    mock.upload = 'ok'; mock.create = 'error'; mock.review = dto('processing')
    const createsBefore = calls.create
    await retry.click()
    // 5b. The upload succeeds but creating the review fails: retry must not upload again and must resend the same key.
    await page.getByRole('alert').filter({ hasText: 'không khả dụng' }).waitFor()
    // Retry -> upload (cancel appears, takes focus, then unmounts) -> create fails: focus ends on the retry button, not <body>.
    // The alert above may still be the previous attempt's: wait for THIS attempt's failed review request, then for focus to settle.
    for (let i = 0; i < 100 && calls.create === createsBefore; i += 1) await page.waitForTimeout(50) // the mock sees requests in this process
    await page.waitForFunction(() => document.querySelector('[aria-busy="true"]') === null)
    expect(calls.create === createsBefore + 1, `${width}px: retry made ${calls.create - createsBefore} review requests`)
    expect(await focusedText('Thử lại'), `${width}px: focus lost after retry (${JSON.stringify(await describeFocus())})`)
    mock.create = 'ok'
    await page.getByRole('button', { name: 'Thử lại' }).click()

    // 6. Status screen while processing: no report action, leaving says the review keeps running.
    await page.getByRole('heading', { name: 'Đang xử lý' }).waitFor()
    expect(calls.upload === uploads + 1, `${width}px: ${calls.upload - uploads} uploads for one file (expected exactly 1)`)
    const [keyA, keyB] = calls.keys.slice(-2)
    expect(keyA && keyA === keyB, `${width}px: retrying the review request changed the Idempotency-Key`)
    m = await measure()
    expect(m.overflow <= 0 && m.small.length === 0 && m.tiny.length === 0, `${width}px: status screen ${m.overflow} ${m.small.join('; ')} ${m.tiny.join('; ')}`)
    expect(m.mainWidth >= width - 1, `${width}px: status screen is ${m.mainWidth}px wide`)
    expect(await page.getByRole('button', { name: 'Xem báo cáo' }).count() === 0, `${width}px: report action shown without a report`)
    expect(/vẫn tiếp tục/.test(await page.locator('main').textContent()), `${width}px: leaving a running review is not explained`)

    // 7. A failed review: the reason, and a way to start over.
    mock.review = dto('failed-pipeline')
    await page.goto(`${APP}/ai-review?review=${RID}`)
    await page.getByRole('heading', { name: 'Không thể hoàn tất' }).waitFor()
    expect(await page.getByRole('button', { name: 'Chọn tệp khác' }).count() === 1, `${width}px: no way to start over after a failure`)
    expect(await page.getByRole('button', { name: 'Xem báo cáo' }).count() === 0, `${width}px: report action on a failed review`)
    results.push({ width, ok: true })
  }

  // 7b. Rapid transitions (390 px). The page's fetch is wrapped so a tap on "Hủy tải lên" can be fired at an exact moment
  //     relative to the upload response: as it lands (still uploading) or after the upload finished (a stale button).
  await page.setViewportSize({ width: 390, height: 780 })
  const tapCancelWhenUploadLands = (timing) => page.evaluate((when) => {
    const original = window.__originalFetch ?? window.fetch
    window.__originalFetch = original
    // 'landing': tapped as the upload response arrives (the upload is still being read). 'late': tapped the moment the review
    // request starts, i.e. after the upload finished but before React re-rendered, so the upload-step button is still mounted.
    const tap = () => { window.__cancelTapped = Boolean(document.querySelector('.contract-review__cancel')); document.querySelector('.contract-review__cancel')?.click() }
    window.fetch = (input, init) => {
      const url = String(input)
      if (when === 'late' && /\/api\/v1\/contracts\/[^/]+\/reviews$/.test(url)) { window.fetch = original; tap() }
      const promise = original(input, init)
      if (when === 'landing' && url.endsWith('/api/v1/contracts') && init?.method === 'POST') {
        window.fetch = original
        promise.then(() => queueMicrotask(tap), () => {})
      }
      return promise
    }
  }, timing)
  const freshUpload = async () => {
    await page.goto(`${APP}/ai-review`)
    await page.getByRole('heading', { level: 1, name: 'Rà soát hợp đồng bằng AI' }).waitFor()
    await pick(pdf)
    await acknowledge()
  }
  mock.upload = 'ok'; mock.create = 'ok'; mock.hold = false; mock.review = dto('processing')
  // The upload answers after the 600 ms early-tap window, so the taps below test the upload race, not the double-tap guard.
  mock.delay = 800

  // A tap as the response lands: the upload is stopped, nothing is created and nothing stale is published.
  await freshUpload()
  let created = calls.create
  await tapCancelWhenUploadLands('landing')
  await start().click()
  await page.getByRole('status').filter({ hasText: 'Đã dừng tải lên' }).waitFor()
  await page.waitForTimeout(600)
  expect(calls.create === created, `rapid: a review was created after a cancel that landed with the upload response (${calls.create - created})`)
  expect(await page.getByRole('heading', { name: 'Đang xử lý' }).count() === 0, 'rapid: a stale review screen replaced the cancelled upload')

  // A late tap (the button was rendered for the upload step, the upload has finished): ignored, exactly one review.
  await freshUpload()
  created = calls.create
  await tapCancelWhenUploadLands('late')
  await start().click()
  await page.getByRole('heading', { name: 'Đang xử lý' }).waitFor()
  await page.waitForTimeout(600)
  expect(calls.create === created + 1, `rapid: late cancel produced ${calls.create - created} review requests (expected 1)`)
  expect(await page.evaluate(() => window.__cancelTapped) === true, 'rapid: the late tap did not hit a mounted cancel button, so the race was not exercised')
  expect(await page.getByText('Đã dừng tải lên').count() === 0, 'rapid: a late cancel claimed the upload was stopped while the review went ahead')

  // Focus when "Hủy tải lên" unmounts on its own (upload done, review being created) and when the status screen opens.
  mock.delay = 0
  await freshUpload()
  mock.hold = true; mock.holdCreate = true
  await start().click()
  await page.getByRole('button', { name: 'Hủy tải lên' }).waitFor()
  expect(await focusedText('Hủy tải lên'), `rapid: focus not on cancel during upload (${JSON.stringify(await describeFocus())})`)
  mock.hold = false; release()
  await page.getByRole('status').filter({ hasText: 'Đang tạo yêu cầu rà soát' }).waitFor()
  // The review request is held, so this state is stable: polling only waits for the focus effect, it cannot skip past a bug.
  const createFocused = await focusSettles('not-body')
  const duringCreate = await describeFocus()
  expect(createFocused, `rapid: focus fell to <body> when cancel unmounted (${JSON.stringify(duringCreate)})`)
  mock.holdCreate = false; releaseCreate()
  await page.getByRole('heading', { name: 'Đang xử lý' }).waitFor()
  const statusFocused = await focusSettles('not-body')
  const onStatus = await describeFocus()
  expect(statusFocused, `rapid: focus fell to <body> when the status screen opened (${JSON.stringify(onStatus)})`)
  results.push({ rapid: 'ok', duringCreate: duringCreate.text, onStatus: onStatus.text })

  // 8. 200% zoom on 320-430 px phones (160-215 CSS px): no sideways scroll, the start action stays reachable.
  for (const width of [160, 195, 215]) {
    await page.setViewportSize({ width, height: 400 })
    await page.goto(`${APP}/ai-review`)
    await page.getByRole('heading', { level: 1 }).first().waitFor()
    await pick(pdf)
    const m = await measure()
    expect(m.overflow <= 0, `${width}px: page scrolls sideways by ${m.overflow}px`)
    await start().scrollIntoViewIfNeeded()
    const box = await start().boundingBox()
    expect(box && box.x >= 0 && box.x + box.width <= width + 1, `${width}px: start button clipped`)
    results.push({ width, ok: true })
  }

  // 9. Keyboard: the file picker is reachable and shows a visible focus ring.
  await page.setViewportSize({ width: 390, height: 780 })
  await page.goto(`${APP}/ai-review`)
  await page.getByRole('heading', { level: 1 }).first().waitFor()
  let ring = null
  for (let i = 0; i < 8 && !ring; i += 1) {
    await page.keyboard.press('Tab')
    ring = await page.evaluate(() => {
      const el = document.activeElement
      if (!(el instanceof HTMLInputElement) || el.type !== 'file') return null
      const label = el.closest('label')
      return label ? getComputedStyle(label).outlineStyle !== 'none' && parseFloat(getComputedStyle(label).outlineWidth) >= 2 : false
    })
  }
  expect(ring === true, 'keyboard: file picker not reached or its focus ring is not visible')
  return results
}
