// Task 19 browser check (1/3): multi-page contract input, functional behaviour (A-F, M, N). Not part of `node --test`.
// DESKTOP ENGINE EMULATION ONLY (Chromium / WebKit via Playwright): never evidence for a physical Android or iOS device.
// Every request is mocked in the browser (synthetic Supabase session + API answers); nothing reaches Supabase or the backend.
// The dev server runs React in StrictMode (src/main.tsx), so every mount below is the StrictMode double mount.
//   cd frontend && VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome   (or: playwright-cli close-all && playwright-cli open --browser=webkit)
//   playwright-cli run-code --filename=tests/browser/multi-page-input.check.js
// Returns JSON: { summaryLine, summary: { pass, fail, knownFail, na }, engine, version,
//   results: { name: PASS | FAIL: why | KNOWN-FAIL: why | N/A (why) }, notes }.
// Paths (dev-server URL, fixture folder, worst-case folder) are overridden only in the CONFIG block at the top of the prelude.
// The prelude (mocks, capture, fault injection) is copied in multi-page-lifecycle/-rasterizer.check.js: run-code scripts are standalone.
// After editing it here, copy the text between the two "shared prelude" markers into the other two files.
async page => {
  // ---------- shared prelude (keep identical across the three multi-page checks) ----------
  // CONFIG: the only way to override paths. `playwright-cli run-code` evaluates each script in a fresh scope: neither a
  // `globalThis.*` set by an earlier run-code call nor a shell environment variable is visible here (both verified), so edit
  // these values (or run an edited copy) on another machine. Paths are absolute because setInputFiles has no project root.
  const CONFIG = {
    app: 'http://localhost:5182', // the dev server above
    fixtureDir: 'E:/project/safenest-ai-mobile-iphone/frontend/tests/fixtures/pages/', // committed fixtures, for setInputFiles(path)
    worstDir: 'C:/Users/quang/AppData/Local/Temp/t19-worst/', // make_page_fixtures.py --worst-case output (never committed)
    knownFail: {}, // name -> reason: an assertion listed here still runs; while it fails it is reported KNOWN-FAIL, not FAIL
  }
  const APP = CONFIG.app
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const PAGES = '/tests/fixtures/pages/' // served by the dev server (fixtures are read in the page: run-code has no fs)
  const FIX_DIR = CONFIG.fixtureDir
  const browser = page.context().browser()
  const engine = browser?.browserType().name() ?? 'unknown'
  const results = {}, notes = {}
  const KNOWN = CONFIG.knownFail
  const expect = (ok, message) => { if (!ok) throw new Error(message) }
  const check = async (name, fn) => {
    try { await fn(); results[name] = KNOWN[name] ? `PASS (listed as known-fail: ${KNOWN[name]})` : 'PASS' }
    catch (error) { results[name] = `${KNOWN[name] ? 'KNOWN-FAIL' : 'FAIL'}: ${String(error?.message ?? error).slice(0, 400)}` }
  }
  // One line for the reader: counts per outcome over every named assertion.
  const summarize = () => {
    const values = Object.values(results)
    const summary = { pass: values.filter((v) => v.startsWith('PASS')).length, fail: values.filter((v) => v.startsWith('FAIL')).length,
      knownFail: values.filter((v) => v.startsWith('KNOWN-FAIL')).length, na: values.filter((v) => v.startsWith('N/A')).length }
    return { summary, summaryLine: `${engine} ${browser?.version()}: ${summary.pass} PASS, ${summary.fail} FAIL, ${summary.knownFail} KNOWN-FAIL, ${summary.na} N/A of ${values.length}` }
  }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'tenant@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const CID = '11111111-1111-4111-8111-111111111111', RID = '22222222-2222-4222-8222-222222222222'
  // mock.uploads / mock.creates / mock.gets: queued one-shot answers ('abort' or an HTTP status); empty queue = success.
  const mock = { uploads: [], creates: [], gets: [], review: 'processing', holdUpload: false }
  const calls = { upload: 0, create: 0, get: 0, keys: [], multipart: [], unexpected: [] }
  let releaseUpload = () => {}
  const json = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const fail = (route, answer) => answer === 'abort' ? route.abort('failed').catch(() => {}) : json(route, answer, { error: { code: answer === 503 ? 'SERVICE_UNAVAILABLE' : 'X', message: 'x' } })
  // The multipart body as the server would see it: content type, number of parts, each part's field name, file name, type.
  const parseMultipart = (req) => {
    const type = req.headers()['content-type'] || ''
    const boundary = /boundary=(.+)$/.exec(type)?.[1]
    const body = req.postDataBuffer()
    if (!boundary || !body) return { type, parts: null }
    const parts = body.toString('latin1').split(`--${boundary}`).slice(1).filter((part) => !part.startsWith('--'))
      .map((part) => ({
        name: /name="([^"]*)"/.exec(part)?.[1],
        filename: /filename="([^"]*)"/.exec(part)?.[1],
        type: /\r\nContent-Type: ([^\r\n]+)/i.exec(part)?.[1],
      }))
    return { type, parts }
  }
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => route.request().method() === 'OPTIONS'
    ? route.fulfill({ status: 204, headers: cors })
    : route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) }))
  let reviewFixtures = {}
  await page.context().route(`${API}/**`, async (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (path === '/api/v1/me') return json(route, 200, { user_id: user.id, full_name: 'Người thuê mẫu', phone: null, phone_sharing_consent_at: null, roles: ['tenant'] })
    if (path === '/api/v1/contracts' && req.method() === 'POST') {
      calls.upload += 1
      calls.multipart.push(parseMultipart(req))
      if (mock.holdUpload) await new Promise((resolve) => { releaseUpload = resolve })
      const answer = mock.uploads.shift()
      if (answer !== undefined) return fail(route, answer)
      return json(route, 201, { contract_id: CID, original_filename: 'x.pdf', detected_content_type: 'application/pdf', size_bytes: 2048 })
    }
    if (path === '/api/v1/contracts' && req.method() === 'GET') return json(route, 200, { items: [], has_more: false })
    if (path === '/api/v1/rooms') return json(route, 200, { items: [], has_more: false }) // SafeRoom screen (in-app navigation)
    if (path === `/api/v1/contracts/${CID}/reviews` && req.method() === 'POST') {
      calls.create += 1
      calls.keys.push(req.headers()['idempotency-key'])
      const answer = mock.creates.shift()
      if (answer !== undefined) return fail(route, answer)
      return json(route, 202, { review_id: RID, contract_id: CID, status: 'queued' })
    }
    if (path === `/api/v1/reviews/${RID}`) {
      calls.get += 1
      const answer = mock.gets.shift()
      if (answer !== undefined) return fail(route, answer)
      return json(route, 200, { ...reviewFixtures[mock.review], review_id: RID, contract_id: CID })
    }
    calls.unexpected.push(`${req.method()} ${path}`)
    return json(route, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
  })

  // Test-side instrumentation, installed before the app runs on every load of the test page:
  //  - fetch wrapper: for a FormData body with `file`, records name/type/size/SHA-256 (crypto.subtle, in the page) and the PDF base64;
  //  - window.__fail = 'getContext-null' | 'getContext-throw' | 'toBlob-null' | 'toBlob-throw' | 'decode' fault injection;
  //  - window.__hold(): every toBlob waits until window.__release() (deterministic windows for cancel/back/rotation/visibility);
  //  - window.__makeImage(w, h, kind): a synthetic page image (base64) made with the untouched toBlob;
  //  - window.name === 'no-toBlob' (set by the capability check before load): deletes HTMLCanvasElement.prototype.toBlob.
  const instrument = () => {
    if (window.__instrumented) return
    window.__instrumented = true
    const toBase64 = (bytes) => { let s = ''; for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000)); return btoa(s) }
    const sha256 = async (buffer) => [...new Uint8Array(await crypto.subtle.digest('SHA-256', buffer))].map((b) => b.toString(16).padStart(2, '0')).join('')
    window.__sha256 = sha256
    window.__toBase64 = toBase64
    window.__uploads = []
    const originalFetch = window.fetch
    window.fetch = async function (input, init) {
      const body = init?.body
      if (body instanceof FormData && body.has('file')) {
        const file = body.get('file')
        const buffer = await file.arrayBuffer()
        window.__uploads.push({ url: String(input), method: init.method, fileName: file.name, fileType: file.type, fileSize: file.size,
          sha256: await sha256(buffer), base64: file.type === 'application/pdf' ? toBase64(new Uint8Array(buffer)) : null })
      }
      return originalFetch.call(this, input, init)
    }
    const proto = HTMLCanvasElement.prototype
    const getContext = proto.getContext
    proto.getContext = function (...args) {
      if (window.__fail === 'getContext-null') return null
      if (window.__fail === 'getContext-throw') throw new Error('injected getContext failure')
      return getContext.apply(this, args)
    }
    const toBlob = proto.toBlob
    window.__origToBlob = toBlob
    window.__toBlobSizes = []
    window.__heldCount = 0
    window.__hold = () => { window.__holdPromise = new Promise((resolve) => { window.__release = () => { window.__holdPromise = null; resolve() } }) }
    window.__release = () => {}
    proto.toBlob = function (callback, ...args) {
      window.__toBlobSizes.push([this.width, this.height])
      if (window.__fail === 'toBlob-null') { setTimeout(() => callback(null)); return }
      if (window.__fail === 'toBlob-throw') throw new Error('injected toBlob failure')
      const go = () => toBlob.call(this, callback, ...args)
      if (window.__holdPromise) { window.__heldCount++; window.__holdPromise.then(go) } else go()
    }
    // window.__fail = 'decode': the next <img> load of a blob: URL gets bytes that cannot be decoded (decode failure in the rasterizer).
    const src = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'src')
    Object.defineProperty(HTMLImageElement.prototype, 'src', { ...src, set(value) { src.set.call(this, window.__fail === 'decode' && String(value).startsWith('blob:') ? 'data:image/jpeg;base64,AAAA' : value) } })
    if (window.name === 'no-toBlob') delete proto.toBlob
    window.__makeImage = (width, height, kind = 'doc', type = 'image/jpeg') => new Promise((resolve, reject) => {
      const canvas = document.createElement('canvas')
      canvas.width = width; canvas.height = height
      const ctx = getContext.call(canvas, '2d')
      ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, width, height)
      if (kind === 'doc') {
        ctx.fillStyle = '#123'; ctx.font = `${Math.round(height / 12)}px sans-serif`
        ctx.fillText(`${width}x${height}`, width / 10, height / 4)
        for (let y = height / 3; y < height * 0.9; y += height / 20) ctx.fillRect(width / 10, y, width * 0.8, Math.max(2, height / 200))
      } else if (kind === 'sparse') {
        ctx.fillStyle = '#000'; ctx.fillRect(Math.round(width * 0.2), Math.round(height * 0.8), Math.round(width * 0.4), 1) // one thin signature line
      } // 'white': nothing else
      toBlob.call(canvas, (blob) => blob ? blob.arrayBuffer().then((b) => resolve(toBase64(new Uint8Array(b)))) : reject(new Error('no blob')), type, 0.9)
    })
  }

  const p = await page.context().newPage() // a fresh page: init scripts cannot be removed, so each check owns its page
  const consoleErrors = []
  // WebKit reports the app's viewport meta key `interactive-widget` (unknown to it) as a console error on every load: engine noise.
  p.on('console', (message) => { if (message.type() === 'error' && !/interactive-widget/.test(message.text())) consoleErrors.push(message.text().slice(0, 200)) })
  p.on('pageerror', (error) => consoleErrors.push(`pageerror: ${String(error).slice(0, 200)}`))
  const requests = []
  p.on('request', (request) => requests.push(request.url()))
  const dialogs = []
  p.on('dialog', (dialog) => { dialogs.push(dialog.message()); dialog.accept().catch(() => {}) })
  await p.addInitScript(instrument)
  await p.goto(`${APP}/`)
  await p.evaluate((value) => localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)), session)
  reviewFixtures = await p.evaluate(async () => {
    const module = await import('/src/features/contract-review/devPreviewData.ts')
    return Object.fromEntries(module.devScenarios.map((scenario) => [scenario.id, scenario.review]))
  })
  const version = browser?.version()

  const T = { // copy of src/features/contract-review/pages/pageMessages.ts (asserted verbatim)
    capacity: 'Đã đủ 5 trang. Xóa một trang để thêm trang khác.',
    unsupported: 'Trình duyệt này chưa hỗ trợ ghép nhiều trang. Bạn vẫn có thể tải lên một tệp PDF hoặc một ảnh.',
    cancelled: 'Đã dừng tạo PDF. Các trang vẫn được giữ.',
    settling: 'Đang dừng…',
    hint: 'Tích ô xác nhận để bắt đầu.',
    ambiguity: 'Chưa xác nhận được kết quả tải lên.',
    tooLargeSingle: 'Ảnh này vượt giới hạn tải lên',
    pageProblem: 'Có trang bị lỗi.',
    pending: 'Đang chuẩn bị ảnh xem trước.',
    heic: 'Định dạng ảnh này chưa được hỗ trợ (ví dụ HEIC)',
    decode: 'Không xử lý được ảnh này trên thiết bị này',
    canvas: 'Trình duyệt không xử lý được một trang ảnh.',
    encode: 'Không chuyển được một trang sang JPEG.',
    pdfTooLarge: 'PDF sau khi ghép vượt 20 MiB.',
  }
  const openReview = async () => {
    mock.uploads = []; mock.creates = []; mock.gets = []; mock.review = 'processing'; mock.holdUpload = false
    await p.goto(`${APP}/ai-review`)
    await p.getByRole('heading', { level: 1, name: 'Rà soát hợp đồng bằng AI' }).waitFor()
    await p.locator('.page-list').waitFor()
  }
  const gallery = () => p.locator('.page-list__pick input[type=file]')
  const camera = () => p.locator('.page-list__capture input[type=file]')
  const rows = () => p.locator('.page-list__row')
  const start = () => p.locator('.contract-review__start')
  const stop = () => p.getByRole('button', { name: 'Dừng tạo PDF' })
  const ack = () => p.locator('.data-notice input[type=checkbox]')
  const statusText = () => p.locator('.contract-review__bottom [role=status]').textContent()
  const alerts = async () => (await p.locator('[role=alert]').allTextContents()).join(' | ')
  const image = async (name, width, height, kind = 'doc', mimeType = 'image/jpeg') =>
    ({ name, mimeType, buffer: Buffer.from(await p.evaluate(([w, h, k, t]) => window.__makeImage(w, h, k, t), [width, height, kind, mimeType]), 'base64') })
  const fixture = async (file, as = {}) => {
    const base64 = await p.evaluate(async (url) => window.__toBase64(new Uint8Array(await (await fetch(url)).arrayBuffer())), PAGES + file)
    return { name: as.name ?? file, mimeType: as.mimeType ?? (file.endsWith('.png') ? 'image/png' : file.endsWith('.jpg') ? 'image/jpeg' : 'application/octet-stream'), buffer: Buffer.from(base64, 'base64') }
  }
  const shaOf = (buffer) => p.evaluate((b64) => window.__sha256(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)).buffer), buffer.toString('base64'))
  const stats = () => p.evaluate(async () => ({ ...(await import('/src/features/contract-review/pages/resourceStats.ts')).resourceStats }))
  const thumbs = () => p.evaluate(() => [...document.querySelectorAll('img.page-list__thumb')].map((img) => ({ ok: img.complete && img.naturalWidth > 0, w: img.naturalWidth, h: img.naturalHeight })))
  // Every row has a rendered thumbnail or a problem text; returns the thumbnails' natural sizes in row order.
  const settle = async (count, timeout = 60_000) => {
    await p.waitForFunction((n) => {
      const list = [...document.querySelectorAll('.page-list__row')]
      return list.length === n && list.every((row) => row.querySelector('.page-list__problem') || (row.querySelector('img.page-list__thumb')?.complete && row.querySelector('img.page-list__thumb').naturalWidth > 0))
    }, count, { timeout })
    return thumbs()
  }
  const order = async () => (await thumbs()).map(({ w, h }) => `${w}x${h}`)
  const uploads = () => p.evaluate(() => window.__uploads.map(({ base64, ...rest }) => rest))
  const waitUploads = (n, timeout = 60_000) => p.waitForFunction((n) => window.__uploads.length >= n, n, { timeout })
  // Structural check of a captured PDF, in the page, with pdf-lib loaded through the app's own lazy loader.
  const parsePdf = (index) => p.evaluate(async (i) => {
    const { PDFDocument, PDFName, PDFDict, PDFArray, PDFRawStream } = await (await import('/src/features/contract-review/pages/pdfLib.ts')).loadPdfLib()
    const bytes = Uint8Array.from(atob(window.__uploads[i].base64), (c) => c.charCodeAt(0))
    const doc = await PDFDocument.load(bytes, { updateMetadata: false })
    const info = doc.context.trailerInfo.Info === undefined && doc.context.trailerInfo.Encrypt === undefined
    const catalogKeys = ['AcroForm', 'Names', 'OpenAction', 'AA', 'Metadata', 'Outlines', 'JavaScript'].filter((k) => doc.catalog.get(PDFName.of(k)) !== undefined)
    const pages = doc.getPages().map((page) => {
      const node = page.node
      const xobjects = node.lookup(PDFName.of('Resources'), PDFDict).lookup(PDFName.of('XObject'), PDFDict)
      const images = xobjects ? xobjects.keys().map((k) => xobjects.lookup(k)).filter((o) => o instanceof PDFRawStream) : []
      const filter = images[0]?.dict.lookup(PDFName.of('Filter'))
      const annots = node.get(PDFName.of('Annots'))
      return { ...page.getSize(), images: images.length, dct: (filter instanceof PDFArray ? filter.get(0) : filter) === PDFName.of('DCTDecode'),
        pageKeys: ['Rotate', 'AA'].filter((k) => node.get(PDFName.of(k)) !== undefined), annots: annots === undefined || (annots instanceof PDFArray && annots.size() === 0) }
    })
    return { count: doc.getPageCount(), info, catalogKeys, pages, bytes: bytes.length, header: String.fromCharCode(...bytes.subarray(0, 5)) }
  }, index)
  const localDate = () => p.evaluate(() => { const d = new Date(), z = (v) => String(v).padStart(2, '0'); return `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())}` })
  const reviewScreen = () => p.getByRole('heading', { name: 'Đang xử lý' }).waitFor({ timeout: 60_000 })
  // Opens SafeRoom, then enters the review screen through in-app history (so history.back() is an in-app unmount).
  const enterFromSafeRoom = async () => {
    await p.goto(`${APP}/safe-room`)
    await p.locator('h1', { hasText: 'Tìm phòng trọ' }).waitFor({ state: 'attached' }) // the app (and its popstate listener) is up
    await p.evaluate(() => { history.pushState(null, '', '/ai-review'); dispatchEvent(new PopStateEvent('popstate')) })
    await p.locator('.page-list').waitFor()
  }
  // ---------- end of shared prelude ----------

  await p.setViewportSize({ width: 390, height: 844 })
  // Distinct page sizes identify each page by its thumbnail (rows show "Trang N", not the file name) and in the PDF.
  const A = await image('a.jpg', 1200, 1600), B = await image('b.jpg', 1600, 1200), C = await image('c.jpg', 1000, 1400)
  const thumbOf = { a: '240x320', b: '320x240', c: '228x320' }

  // A. Gallery: three images, in order, thumbnails rendered under StrictMode; object URLs match the rendered thumbnails.
  await check('A.gallery-order-thumbnails', async () => {
    await openReview()
    await gallery().setInputFiles([A, B, C])
    const t = await settle(3)
    expect(t.every((x) => x.ok), 'a thumbnail did not render')
    expect((await order()).join() === [thumbOf.a, thumbOf.b, thumbOf.c].join(), `order ${await order()}`)
    const s = await stats()
    expect(s.liveObjectUrls === 3 && s.liveCanvases === 0, `resourceStats ${JSON.stringify(s)} for 3 thumbnails`)
  })
  // ...and after leaving the screen inside the app (history back to SafeRoom, i.e. unmount) and coming back.
  await check('A.thumbnails-after-in-app-navigation', async () => {
    await enterFromSafeRoom()
    await gallery().setInputFiles([A, B])
    await settle(2)
    await p.evaluate(() => history.back()) // in-app navigation: popstate -> SafeRoom, the flow unmounts
    await p.locator('.page-list').waitFor({ state: 'detached' })
    expect((await stats()).liveObjectUrls === 0, `object URLs left after unmount: ${JSON.stringify(await stats())}`)
    await p.evaluate(() => { history.pushState(null, '', '/ai-review'); dispatchEvent(new PopStateEvent('popstate')) })
    await p.locator('.page-list').waitFor()
    expect(await rows().count() === 0, 'pages survived an unmount')
    await gallery().setInputFiles([C, A])
    const t = await settle(2)
    expect(t.every((x) => x.ok) && (await order()).join() === [thumbOf.c, thumbOf.a].join(), `thumbnails after return ${JSON.stringify(t)}`)
    expect((await stats()).liveObjectUrls === 2, `resourceStats ${JSON.stringify(await stats())}`)
  })

  // B. Capacity and over-limit.
  await check('B.capacity-five-camera-shots', async () => {
    await openReview()
    for (let i = 1; i <= 5; i += 1) await camera().setInputFiles(await image(`cam-${i}.jpg`, 900 + i * 10, 1200))
    await settle(5)
    expect(await gallery().isDisabled() && await camera().isDisabled(), 'add controls enabled at 5 pages')
    expect(await p.getByText(T.capacity).isVisible(), 'capacity text not visible')
  })
  await check('B.over-limit-alert-accumulates', async () => {
    await openReview()
    await gallery().setInputFiles([A, B, C])
    await gallery().setInputFiles([await image('d.jpg', 800, 1000), await image('e.jpg', 800, 1000), await image('f.jpg', 800, 1000), await image('g.jpg', 800, 1000)])
    await settle(5)
    const alert = p.locator('.page-list__not-added')
    expect((await alert.textContent()).startsWith('Chưa thêm: f.jpg, g.jpg. Chỉ được tối đa 5 trang.'), `alert: ${await alert.textContent()}`)
    await p.waitForTimeout(1500)
    expect(await alert.isVisible(), 'over-limit alert disappeared on its own')
    await p.getByRole('button', { name: 'Xóa trang 5' }).click()
    await gallery().setInputFiles([await image('h.jpg', 800, 1000), await image('i.jpg', 800, 1000)])
    await settle(5)
    expect((await alert.locator('p').textContent()) === 'Chưa thêm: f.jpg, g.jpg, i.jpg. Chỉ được tối đa 5 trang.', `accumulated alert: ${await alert.textContent()}`)
    await p.getByRole('button', { name: 'Đã hiểu' }).click()
    expect(await alert.count() === 0, 'alert not dismissed by "Đã hiểu"')
  })
  await check('B.no-dedupe-same-name-size-date', async () => {
    await openReview()
    const same = await image('IMG_0001.jpg', 900, 1200)
    await gallery().setInputFiles([same, { ...same }])
    await settle(2)
    await gallery().setInputFiles(same)
    await settle(3)
  })

  // C. Reorder / remove: announcements, boundaries, focus.
  await check('C.reorder-announce-boundaries', async () => {
    await openReview()
    await gallery().setInputFiles([A, B, C])
    await settle(3)
    expect(await p.getByRole('button', { name: 'Chuyển trang 1 lên trước' }).isDisabled(), 'first row up enabled')
    expect(await p.getByRole('button', { name: 'Chuyển trang 3 xuống sau' }).isDisabled(), 'last row down enabled')
    await p.getByRole('button', { name: 'Chuyển trang 3 lên trước' }).click()
    expect((await order()).join() === [thumbOf.a, thumbOf.c, thumbOf.b].join(), `after up: ${await order()}`)
    expect(await p.locator('.page-list [role=status]').textContent() === 'Trang đã chuyển đến vị trí 2 trên 3.', `announcement: ${await p.locator('.page-list [role=status]').textContent()}`)
    expect(await p.evaluate(() => document.activeElement?.getAttribute('aria-label')) === 'Chuyển trang 2 lên trước', 'focus not kept on the moved page')
    await p.getByRole('button', { name: 'Chuyển trang 1 xuống sau' }).click()
    expect((await order()).join() === [thumbOf.c, thumbOf.a, thumbOf.b].join(), `after down: ${await order()}`)
    expect(await p.locator('.page-list [role=status]').textContent() === 'Trang đã chuyển đến vị trí 2 trên 3.', 'down announcement')
    await p.getByRole('button', { name: 'Chuyển trang 2 lên trước' }).click() // c,a,b -> a,c,b
    expect((await order()).join() === [thumbOf.a, thumbOf.c, thumbOf.b].join(), `final order ${await order()}`)
  })
  await check('C.remove-focus-middle-last-only', async () => {
    await openReview()
    await gallery().setInputFiles([A, B, C])
    await settle(3)
    const focused = () => p.evaluate(() => document.activeElement?.getAttribute('aria-label') ?? document.activeElement?.tagName)
    await p.getByRole('button', { name: 'Xóa trang 2' }).click()
    expect((await order()).join() === [thumbOf.a, thumbOf.c].join(), `after middle removal ${await order()}`)
    // Focus goes to the neighbour's "Xem lớn", never its "Xóa" (a touch double tap would delete two pages); the removal is announced.
    const announced = () => p.locator('.page-list [role=status]').textContent()
    expect(await focused() === 'Xem lớn trang 2', `focus after middle removal: ${await focused()}`)
    expect(await announced() === 'Đã xóa trang 2.', `announcement after middle removal: ${await announced()}`)
    await p.getByRole('button', { name: 'Xóa trang 2' }).click()
    expect(await focused() === 'Xem lớn trang 1', `focus after last removal: ${await focused()}`)
    await p.getByRole('button', { name: 'Xóa trang 1' }).click()
    expect(await p.evaluate(() => document.activeElement === document.querySelector('.page-list__pick input')), `focus after removing the only page: ${await focused()}`)
    expect((await stats()).liveObjectUrls === 0, `object URLs after removing all: ${JSON.stringify(await stats())}`)
  })

  // D. Bad files.
  await check('D.corrupt-and-heic-rows-block-start', async () => {
    await openReview()
    const base = await stats()
    await gallery().setInputFiles([A, await fixture('corrupt.jpg'), await fixture('fake.heic', { mimeType: 'image/heic' }), await fixture('fake.heif', { mimeType: 'image/heif' })])
    await settle(4)
    const problems = await p.locator('.page-list__row').evaluateAll((list) => list.map((row) => row.querySelector('.page-list__problem')?.textContent ?? ''))
    expect(problems[0] === '' && problems[1].startsWith(T.decode) && problems[2].startsWith(T.heic) && problems[3].startsWith(T.heic), `problems ${JSON.stringify(problems)}`)
    await ack().check()
    const before = calls.upload
    await start().click()
    expect((await alerts()).includes(T.pageProblem), `no page-problem alert: ${await alerts()}`)
    await p.waitForTimeout(200)
    expect(calls.upload === before, 'uploaded with an error page')
    for (let i = 0; i < 3; i += 1) await p.getByRole('button', { name: 'Xóa trang 2' }).click()
    expect(!(await alerts()).includes(T.pageProblem), 'page-problem alert stays after removing the bad pages')
    expect(!(await start().isDisabled()), 'start disabled after removing bad pages')
    const s = await stats()
    expect(s.liveObjectUrls === base.liveObjectUrls + 1 && s.liveCanvases === 0, `resourceStats after failures ${JSON.stringify(s)}`)
  })
  // Spec §8 ("Hiện thành trang lỗi nêu tên tệp"): an error row names the file (unsupported type and decode failure); a long
  // name wraps inside the row at 320 px.
  await check('D.error-row-names-the-file', async () => {
    await p.setViewportSize({ width: 320, height: 780 })
    await openReview()
    const long = 'anh-chup-hop-dong-thue-phong-tro-trang-thu-hai-ban-goc-khong-chinh-sua-rat-dai.heic'
    await gallery().setInputFiles([await fixture('fake.heic', { name: long, mimeType: 'image/heic' }), await fixture('corrupt.jpg', { name: 'scan-trang-3.jpg' })])
    await settle(2)
    const problems = await p.locator('.page-list__problem').allTextContents()
    expect(problems.length === 2 && problems[0].includes(long) && problems[1].includes('scan-trang-3.jpg'), `problem rows: ${JSON.stringify(problems)}`)
    expect(await p.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0, 'a long file name overflows at 320 px')
    await p.setViewportSize({ width: 390, height: 844 })
  })
  await check('D.truncated-jpeg-ui-usable', async () => {
    await openReview()
    const base = await stats()
    await gallery().setInputFiles([await fixture('truncated.jpg'), B])
    await settle(2)
    const problem = await rows().first().locator('.page-list__problem').count()
    notes.truncatedJpeg = problem ? 'error row (decode-failed)' : `partially decoded (thumbnail ${JSON.stringify((await thumbs())[0])})`
    await p.getByRole('button', { name: 'Xóa trang 1' }).click()
    await p.getByRole('button', { name: 'Xóa trang 1' }).click()
    expect(await gallery().isEnabled(), 'add control unusable')
    const s = await stats()
    expect(s.liveObjectUrls === base.liveObjectUrls && s.liveCanvases === base.liveCanvases, `counters ${JSON.stringify(s)} vs ${JSON.stringify(base)}`)
  })
  await check('D.android-picker-empty-mime', async () => {
    await openReview()
    const jpg = await fixture('tiny-300x200.jpg', { name: 'IMG_1.jpg', mimeType: '' })
    await gallery().setInputFiles(jpg)
    await settle(1)
    expect(await rows().first().locator('.page-list__problem').count() === 0 && (await thumbs())[0]?.ok, 'IMG_1.jpg with an empty type not accepted')
    await gallery().setInputFiles(await fixture('fake.heic', { name: 'IMG_2.heic', mimeType: '' }))
    await settle(2)
    expect((await rows().nth(1).locator('.page-list__problem').textContent()).includes('HEIC'), 'IMG_2.heic with an empty type not an error row naming HEIC')
  })
  await check('D.single-pick-then-pick-again', async () => {
    await openReview()
    await gallery().setInputFiles(A)
    await settle(1)
    await gallery().setInputFiles(B)
    await settle(2)
    expect((await order()).join() === [thumbOf.a, thumbOf.b].join(), `order ${await order()}`)
  })

  // E. Acknowledgement gates Start; the notice is the labelled test-only placeholder.
  await check('E.acknowledgement-gates-start', async () => {
    await openReview()
    await gallery().setInputFiles([A, B])
    await settle(2)
    const notice = p.locator('.data-notice')
    expect(await start().isDisabled(), 'start enabled before the acknowledgement')
    expect(await notice.getByText(T.hint).isVisible(), 'hint not visible')
    const before = calls.upload + calls.create
    await start().click({ force: true }).catch(() => {})
    await p.waitForTimeout(300)
    expect(calls.upload + calls.create === before && (await uploads()).length === 0, 'a request was sent without the acknowledgement')
    await ack().check()
    expect(!(await start().isDisabled()), 'start disabled after ticking')
    expect(await notice.getByText(T.hint).count() === 0, 'hint stays after ticking')
    const text = await notice.textContent()
    expect(text.includes('SAFENEST AI sử dụng tài liệu bạn tải lên') && text.includes('Vui lòng không tải lên tài liệu chứa thông tin nhạy cảm không cần thiết.'), `demo notice text missing: ${text}`)
    expect(text.includes('Tôi đã đọc và hiểu thông báo xử lý dữ liệu trên.'), 'acknowledgement label missing')
    expect(!text.includes('THỬ NGHIỆM'), 'the old test-only label is still shown')
    expect(await notice.locator('a').count() === 0 && !/chính sách/i.test(text), 'policy link/wording shown (there is no approved policy URL)')
    expect(!/đã được duyệt|approved|tuân thủ|mã hóa/iu.test(text), `approval/compliance wording: ${text}`)
  })

  // F. Upload structure (with the C reorder), no pdf-lib before Start, local-date file name, structural PDF.
  await check('F.no-pdf-lib-before-start-and-pdf-structure', async () => {
    requests.length = 0
    await openReview()
    await gallery().setInputFiles([A, B, C])
    await settle(3)
    await p.getByRole('button', { name: 'Chuyển trang 3 lên trước' }).click() // final order a, c, b
    await ack().check()
    expect(!requests.some((url) => /pdf-lib/i.test(url)), `pdf-lib requested before Start: ${requests.filter((url) => /pdf-lib/i.test(url))}`)
    const before = { ...calls, unexpected: calls.unexpected.length }
    await start().click()
    await reviewScreen()
    expect(requests.some((url) => /pdf-lib/i.test(url)), 'pdf-lib request not seen after Start (detector broken)')
    expect(calls.upload === before.upload + 1 && calls.create === before.create + 1 && calls.unexpected.length === before.unexpected, `requests: ${JSON.stringify({ upload: calls.upload - before.upload, create: calls.create - before.create, unexpected: calls.unexpected })}`)
    const [u] = await uploads()
    const date = await localDate()
    expect(u.fileType === 'application/pdf' && /^hop-dong-\d{4}-\d{2}-\d{2}-\d+-trang\.pdf$/.test(u.fileName) && u.fileName === `hop-dong-${date}-3-trang.pdf`, `file ${u.fileName} ${u.fileType} (local date ${date})`)
    const mp = calls.multipart.at(-1)
    notes.multipart = mp
    expect(/^multipart\/form-data; boundary=/.test(mp.type), `content type ${mp.type}`)
    if (mp.parts === null) notes.multipartBody = `${engine}: request body not exposed to page.route; part checks use the in-page FormData capture`
    else expect(mp.parts.length === 1 && mp.parts[0].name === 'file' && mp.parts[0].type === 'application/pdf' && mp.parts[0].filename === u.fileName, `parts ${JSON.stringify(mp.parts)}`)
    const pdf = await parsePdf(0)
    notes.pdf3 = { bytes: pdf.bytes, pages: pdf.pages.map(({ width, height }) => `${width}x${height}`) }
    expect(pdf.header === '%PDF-' && pdf.count === 3, `pages ${pdf.count}`)
    expect(pdf.pages.map(({ width, height }) => `${width}x${height}`).join() === '600x800,500x700,800x600', `page sizes ${notes.pdf3.pages}`)
    expect(pdf.info && pdf.catalogKeys.length === 0, `info/catalog ${pdf.info} ${pdf.catalogKeys}`)
    expect(pdf.pages.every((x) => x.images === 1 && x.dct && x.pageKeys.length === 0 && x.annots), `page objects ${JSON.stringify(pdf.pages)}`)
  })
  await check('F.single-page-original-bytes', async () => {
    await p.evaluate(() => { window.__uploads.length = 0 })
    await openReview()
    const tiny = await fixture('tiny-300x200.jpg')
    await gallery().setInputFiles(tiny)
    await settle(1)
    await ack().check()
    await start().click()
    await reviewScreen()
    const [u] = await uploads()
    expect(u.sha256 === await shaOf(tiny.buffer) && u.fileName === 'tiny-300x200.jpg' && u.fileType === 'image/jpeg', `uploaded ${JSON.stringify(u)}`)
  })
  await check('F.single-24mpx-blocked', async () => {
    await p.evaluate(() => { window.__uploads.length = 0 })
    await openReview()
    await gallery().setInputFiles(`${FIX_DIR}huge-6000x4000.jpg`)
    await settle(1, 120_000)
    await ack().check()
    const before = calls.upload
    await start().click()
    expect((await alerts()).includes(T.tooLargeSingle), `no single-image-too-large alert: ${await alerts()}`)
    await p.waitForTimeout(500)
    expect(calls.upload === before && (await uploads()).length === 0, 'a 24 Mpx single image was uploaded')
  })
  await check('F.two-pages-with-24mpx-merged', async () => {
    await p.evaluate(() => { window.__uploads.length = 0 })
    await openReview()
    await gallery().setInputFiles(`${FIX_DIR}huge-6000x4000.jpg`)
    await gallery().setInputFiles(A)
    await settle(2, 120_000)
    await ack().check()
    await start().click()
    await reviewScreen()
    const pdf = await parsePdf(0)
    notes.pdfHuge = { bytes: pdf.bytes, pages: pdf.pages.map(({ width, height }) => `${width}x${height}`) }
    expect(pdf.count === 2 && Math.max(pdf.pages[0].width, pdf.pages[0].height) * 2 <= 2600 && pdf.pages[0].width * pdf.pages[0].height * 4 <= 5_500_000, `huge page ${notes.pdfHuge.pages[0]}`)
    expect(`${pdf.pages[1].width}x${pdf.pages[1].height}` === '600x800', `second page ${notes.pdfHuge.pages[1]}`)
  })

  // M. Reload clears everything: no pages, no console errors, no storage residue.
  await check('M.reload-clean', async () => {
    await openReview()
    await gallery().setInputFiles([A, B])
    await settle(2)
    await ack().check()
    consoleErrors.length = 0
    await p.reload()
    await p.locator('.page-list').waitFor()
    await p.waitForTimeout(500)
    expect(await rows().count() === 0 && !(await ack().isChecked()), 'pages or acknowledgement survived a reload')
    expect(consoleErrors.length === 0, `console errors: ${consoleErrors.join(' / ')}`)
  })

  // N. Responsive and accessibility with 5 pages and the over-limit alert.
  await check('N.responsive-accessibility', async () => {
    const small = await Promise.all([1, 2, 3, 4, 5, 6].map((i) => image(`n-${i}.jpg`, 600 + i, 800)))
    const issues = []
    for (const width of [320, 375, 390, 430, 160, 195, 215]) {
      await p.setViewportSize({ width, height: width < 300 ? 400 : 780 })
      await openReview()
      await gallery().setInputFiles(small)
      await settle(5)
      await ack().check()
      const m = await p.evaluate(() => {
        const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 }
        const targets = [...document.querySelectorAll('.page-list button, .page-list label, .data-notice label')].filter(visible)
        const small = targets.map((el) => ({ el, r: el.getBoundingClientRect() })).filter(({ r }) => r.width < 44 || r.height < 44)
          .map(({ el, r }) => `${(el.getAttribute('aria-label') || el.textContent).trim().slice(0, 24)} ${Math.round(r.width)}x${Math.round(r.height)}`)
        const unlabeled = [...document.querySelectorAll('.page-list__icon-button')].filter((el) => !el.getAttribute('aria-label')).length
        const ids = [...document.querySelectorAll('[id]')].map((el) => el.id)
        const duplicates = ids.filter((id, i) => ids.indexOf(id) !== i)
        const statusRegions = document.querySelectorAll('.page-list [role=status], .contract-review__bottom [role=status]').length
        return { overflow: document.documentElement.scrollWidth - innerWidth, small, unlabeled, duplicates, statusRegions, alert: !!document.querySelector('.page-list__not-added') }
      })
      if (m.overflow > 0) issues.push(`${width}px overflow ${m.overflow}`)
      if (m.small.length) issues.push(`${width}px small: ${m.small.join('; ')}`)
      if (m.unlabeled || m.duplicates.length || m.statusRegions !== 2 || !m.alert) issues.push(`${width}px a11y ${JSON.stringify(m)}`)
    }
    await p.setViewportSize({ width: 390, height: 844 })
    expect(issues.length === 0, issues.join(' | '))
  })

  notes.unexpectedRequests = calls.unexpected
  notes.dialogs = dialogs
  await p.close()
  return JSON.stringify({ check: 'multi-page-input', ...summarize(), engine, version, strictMode: 'dev server renders <StrictMode> (src/main.tsx)', results, notes }, null, 1)
}
