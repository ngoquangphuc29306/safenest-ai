// Task 19 browser check (2/3): multi-page contract input, races / lifecycle / fault injection / retry / storage (G-J).
// DESKTOP ENGINE EMULATION ONLY (Chromium / WebKit via Playwright): never evidence for a physical Android or iOS device.
// Background/foreground and Back are SIMULATED (dispatched events, history.back); real iOS/Android behaviour is Task 22.
// Every request is mocked in the browser; the dev server renders React in StrictMode (src/main.tsx). Same setup as
// multi-page-input.check.js:
//   cd frontend && VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome   (or: playwright-cli close-all && playwright-cli open --browser=webkit)
//   playwright-cli run-code --filename=tests/browser/multi-page-lifecycle.check.js
// Paths are overridden only in the CONFIG block at the top of the prelude (run-code sees no earlier globalThis, no env).
// Returns JSON with summaryLine / summary { pass, fail, knownFail, na } first, then results and notes.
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
  const A = await image('a.jpg', 1200, 1600), B = await image('b.jpg', 1600, 1200)
  const T2 = { decodePrep: 'Không đọc được một trang.', network: 'Không kết nối được máy chủ', unavailable: 'Dịch vụ tạm thời không khả dụng', notFound: 'Không tìm thấy báo cáo này' }
  // Two pages with rendered thumbnails and the acknowledgement ticked: ready to Start.
  const twoPages = async () => {
    await openReview()
    await gallery().setInputFiles([A, B])
    await settle(2)
    await ack().check()
    await p.evaluate(() => { window.__toBlobSizes.length = 0; window.__fail = undefined })
    return stats()
  }
  // toBlob calls made by a PDF preparation (thumbnail canvases are at most 320 px; the test's own images bypass the wrapper).
  const prepEncodes = () => p.evaluate(() => window.__toBlobSizes.filter(([w, h]) => Math.max(w, h) > 320).length)
  const hold = () => p.evaluate(() => window.__hold())
  const release = () => p.evaluate(() => window.__release())
  const startLabel = async () => (await start().textContent()).trim()
  const waitLabel = (label, timeout = 30_000) => p.waitForFunction((text) => document.querySelector('.contract-review__start')?.textContent.trim() === text, label, { timeout })
  // Records every text the bottom status region shows from now on (catches a late 'Đang tạo PDF…' from a cancelled run).
  const watchStatus = () => p.evaluate(() => {
    window.__statusSeen = []
    const region = document.querySelector('.contract-review__bottom [role=status]')
    window.__statusObserver?.disconnect()
    window.__statusObserver = new MutationObserver(() => window.__statusSeen.push(region.textContent))
    window.__statusObserver.observe(region, { childList: true, characterData: true, subtree: true })
  })
  const statusSeen = () => p.evaluate(() => window.__statusSeen)
  const sameStats = (a, b) => a.liveObjectUrls === b.liveObjectUrls && a.liveCanvases === b.liveCanvases
  const setHidden = (hidden) => p.evaluate((h) => {
    if (h) Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' })
    else delete document.visibilityState
    document.dispatchEvent(new Event('visibilitychange'))
  }, hidden)

  // G(a) Double tap on Start: one preparation, one upload, no accidental stop; Start does not move when busy (Task 21a fix 2).
  await check('G.a-double-tap-start', async () => {
    await twoPages()
    const up = calls.upload
    await hold()
    const box0 = await start().boundingBox()
    const x = box0.x + box0.width / 2, y = box0.y + box0.height / 2
    await p.mouse.click(x, y)
    await p.waitForTimeout(80)
    expect(await p.evaluate(([x, y]) => document.elementFromPoint(x, y)?.closest('.contract-review__start') !== null, [x, y]), 'second tap would not land on Start')
    await p.mouse.click(x, y)
    await stop().waitFor()
    const box1 = await start().boundingBox()
    notes.startBox = { before: box0, busy: box1 }
    expect(Math.abs(box0.x - box1.x) < 0.5 && Math.abs(box0.y - box1.y) < 0.5 && Math.abs(box0.width - box1.width) < 0.5, `Start moved: ${JSON.stringify(notes.startBox)}`)
    await p.waitForTimeout(200)
    expect(await stop().isVisible() && !(await statusText()).includes(T.cancelled), 'the second tap stopped the preparation')
    await release()
    await reviewScreen()
    await p.waitForTimeout(300)
    expect(calls.upload === up + 1, `${calls.upload - up} uploads`)
    expect(await prepEncodes() === 2, `${await prepEncodes()} page encodes for 2 pages (more than one preparation)`)
  })

  // G(b,h,i) Stop: ignored right after it appears, works after 600 ms; settling label until the run really ends; no late progress.
  await check('G.b-stop-early-tap-ignored-then-stops', async () => {
    const base = await twoPages()
    const up = calls.upload
    await hold()
    await start().click()
    await stop().waitFor()
    const t0 = Date.now()
    await stop().click()
    const early = Date.now() - t0
    notes.earlyStopTapMs = early
    await p.waitForTimeout(100)
    expect(early < 500, `early tap took ${early} ms to deliver: inconclusive`)
    expect(await stop().isVisible() && !(await statusText()).includes(T.cancelled), 'an early tap (< 600 ms) stopped the preparation')
    await p.waitForTimeout(650)
    await watchStatus()
    await stop().click()
    await p.getByText(T.cancelled).waitFor()
    expect(await startLabel() === T.settling, `label while the cancelled run is still running: ${await startLabel()}`)
    const encodes = await prepEncodes()
    await start().click({ force: true })
    await p.waitForTimeout(200)
    expect(await prepEncodes() === encodes && await startLabel() === T.settling, 'Start ran during settling')
    const t1 = Date.now()
    await release()
    await waitLabel('Bắt đầu rà soát')
    notes.settlingAfterReleaseMs = Date.now() - t1
    await p.waitForTimeout(300)
    expect(calls.upload === up && (await uploads()).length === 0, 'uploaded after stop')
    expect(await rows().count() === 2, 'pages lost after stop')
    expect((await statusText()) === T.cancelled, `status ${await statusText()}`)
    expect(sameStats(await stats(), base), `resourceStats ${JSON.stringify(await stats())} vs ${JSON.stringify(base)}`)
  })
  // CHAINED: G.h reads the status observer installed by G.b, and G.i starts from the state G.b left (stopped, pages kept).
  // If G.b fails they fail too; read G.b first.
  await check('G.h-no-late-progress-after-cancel', async () => {
    const seen = await statusSeen()
    expect(Array.isArray(seen), 'status observer not installed')
    expect(!seen.some((text) => text.includes('Đang tạo PDF')), `late progress shown: ${JSON.stringify(seen)}`)
  })
  await check('G.i-start-again-after-cancel', async () => {
    const up = calls.upload
    await p.evaluate(() => { window.__uploads.length = 0 })
    await start().click()
    await reviewScreen()
    await p.waitForTimeout(300)
    expect(calls.upload === up + 1 && (await uploads()).length === 1, `${calls.upload - up} uploads`)
  })

  // G(c) Back (confirm accepted) while preparing: nothing is uploaded after the held work finishes.
  await check('G.c-back-during-preparing', async () => {
    await twoPages()
    const up = calls.upload
    await hold()
    await start().click()
    await stop().waitFor()
    dialogs.length = 0
    await p.getByRole('button', { name: 'Quay lại SafeRoom' }).click()
    await p.locator('.page-list').waitFor({ state: 'detached' })
    expect(dialogs.includes('Bỏ các trang đã chọn?'), `dialogs ${JSON.stringify(dialogs)}`)
    await release()
    await p.waitForTimeout(1500)
    expect(calls.upload === up, 'uploaded after Back')
    const s = await stats()
    expect(s.liveObjectUrls === 0 && s.liveCanvases === 0, `resourceStats after Back ${JSON.stringify(s)}`)
  })
  // G(d) Unmount through in-app history (the Android Back button is history.back()) while preparing.
  await check('G.d-history-back-unmount-during-preparing', async () => {
    await enterFromSafeRoom()
    await gallery().setInputFiles([A, B])
    await settle(2)
    await ack().check()
    const up = calls.upload
    await hold()
    await start().click()
    await stop().waitFor()
    await p.evaluate(() => history.back())
    await p.locator('.page-list').waitFor({ state: 'detached' })
    await release()
    await p.waitForTimeout(1500)
    expect(calls.upload === up, 'uploaded after unmount')
    const s = await stats()
    expect(s.liveObjectUrls === 0 && s.liveCanvases === 0, `resourceStats after unmount ${JSON.stringify(s)}`)
  })
  // G(e) pagehide then pageshow while preparing: cancelled, nothing uploaded, pages kept.
  await check('G.e-pagehide-pageshow', async () => {
    await twoPages()
    const up = calls.upload
    await hold()
    await start().click()
    await stop().waitFor()
    await p.evaluate(() => { dispatchEvent(new Event('pagehide')); dispatchEvent(new Event('pageshow')) })
    await p.getByText(T.cancelled).waitFor()
    await release()
    await waitLabel('Bắt đầu rà soát')
    await p.waitForTimeout(500)
    expect(calls.upload === up && await rows().count() === 2, `uploads ${calls.upload - up}, rows ${await rows().count()}`)
  })
  // G(f) Hidden while preparing: cancelled, pages kept, Start works again. Hidden once the upload started: not cancelled.
  await check('G.f-hidden-during-preparing-cancels', async () => {
    await twoPages()
    const up = calls.upload
    await hold()
    await start().click()
    await stop().waitFor()
    await setHidden(true)
    await setHidden(false)
    await p.getByText(T.cancelled).waitFor()
    await release()
    await waitLabel('Bắt đầu rà soát')
    await p.waitForTimeout(500)
    expect(calls.upload === up && await rows().count() === 2, `uploads ${calls.upload - up}, rows ${await rows().count()}`)
    await start().click()
    await reviewScreen()
    expect(calls.upload === up + 1, 'Start did not work again after the background stop')
  })
  await check('G.f-hidden-after-upload-started-not-cancelled', async () => {
    await twoPages()
    const up = calls.upload, created = calls.create
    mock.holdUpload = true
    await start().click()
    await p.waitForFunction(() => document.querySelector('.contract-review__bottom [role=status]')?.textContent.includes('Đang tải hợp đồng lên'))
    await p.waitForTimeout(200)
    expect(calls.upload === up + 1, 'upload request not on the wire')
    expect(await stop().count() === 0 && await p.getByRole('button', { name: 'Hủy tải lên' }).isVisible(), 'stop-prepare still shown during the upload')
    await setHidden(true)
    await setHidden(false)
    await p.waitForTimeout(200)
    mock.holdUpload = false
    releaseUpload()
    await reviewScreen()
    expect(calls.create === created + 1, 'the upload was cancelled by going to the background')
  })
  // G(g) Page controls are locked while preparing; rotating the viewport neither cancels nor errors.
  await check('G.g-rotation-during-preparing', async () => {
    await twoPages()
    const up = calls.upload
    await hold()
    await start().click()
    await stop().waitFor()
    const controls = await p.evaluate(() => [...document.querySelectorAll('.page-list__icon-button, .page-list input, .data-notice input')].map((el) => el.disabled))
    // 2 rows x 3 buttons + 2 add inputs + the checkbox; an empty selection must not pass.
    expect(controls.length === 9 && controls.every(Boolean), `page controls while preparing: ${JSON.stringify(controls)}`)
    await p.setViewportSize({ width: 844, height: 390 })
    await p.waitForTimeout(300)
    await p.setViewportSize({ width: 390, height: 844 })
    await p.waitForTimeout(300)
    expect(await stop().isVisible() && !(await statusText()).includes(T.cancelled) && !(await alerts()), `rotation changed the preparation: ${await statusText()} ${await alerts()}`)
    await release()
    await reviewScreen()
    expect(calls.upload === up + 1, `${calls.upload - up} uploads`)
  })
  // startGate: Start refused while thumbnails are still being made (toBlob held).
  await check('G.j-start-blocked-while-thumbnails-pending', async () => {
    await openReview()
    await hold()
    await gallery().setInputFiles([A, B])
    await ack().check()
    const up = calls.upload
    await start().click()
    expect((await alerts()).includes(T.pending), `alerts: ${await alerts()}`)
    await release()
    await settle(2)
    await p.waitForTimeout(200)
    expect(!(await alerts()).includes(T.pending) && calls.upload === up, 'pending alert stays or an upload happened')
  })

  // H. Fault injection during the preparation: safe message, nothing sent, pages kept, counters back to baseline, retry works.
  for (const [fault, text] of [['getContext-null', T.canvas], ['getContext-throw', T.canvas], ['toBlob-null', T.encode], ['toBlob-throw', T.encode], ['decode', T2.decodePrep]]) {
    await check(`H.${fault}`, async () => {
      const base = await twoPages()
      const up = calls.upload
      await p.evaluate((f) => { window.__fail = f }, fault)
      await start().click()
      await p.locator('[role=alert]', { hasText: text }).waitFor({ timeout: 20_000 })
      await p.waitForTimeout(300)
      expect(calls.upload === up && await rows().count() === 2, `uploads ${calls.upload - up}, rows ${await rows().count()}`)
      expect(sameStats(await stats(), base), `resourceStats ${JSON.stringify(await stats())} vs ${JSON.stringify(base)}`)
      expect(await startLabel() === 'Thử lại' && !(await start().isDisabled()), `start after failure: ${await startLabel()}`)
      await p.evaluate(() => { window.__fail = undefined })
      await start().click()
      await reviewScreen()
      expect(calls.upload === up + 1, 'retry after clearing the fault did not upload')
    })
  }

  // I. Retry identity and the ambiguity note.
  await check('I.network-error-retry-same-file', async () => {
    await twoPages()
    await p.evaluate(() => { window.__uploads.length = 0 })
    mock.uploads = ['abort']
    await start().click()
    await p.locator('[role=alert]', { hasText: T2.network }).waitFor()
    expect(await p.getByText(T.ambiguity).isVisible(), 'ambiguity note missing after a network error')
    const encodes = await prepEncodes()
    expect(encodes === 2, `first preparation encoded ${encodes} pages`)
    await start().click()
    await reviewScreen()
    const [first, second] = await uploads()
    expect(first && second && first.sha256 === second.sha256 && first.fileName === second.fileName, `retry sent another file: ${JSON.stringify([first, second])}`)
    // No page was encoded again: the retry reused the cached prepared File (same object, so the same contract attempt).
    expect(await prepEncodes() === encodes, `retry re-encoded pages (${encodes} -> ${await prepEncodes()})`)
  })
  for (const [status, note] of [[415, false], [413, false], [503, true]]) {
    await check(`I.upload-${status}-note-${note ? 'shown' : 'absent'}`, async () => {
      await twoPages()
      mock.uploads = [status]
      await start().click()
      await p.locator('.contract-review__bottom [role=alert]').waitFor()
      expect(await p.getByText(T.ambiguity).count() === (note ? 1 : 0), `ambiguity note ${note ? 'missing' : 'shown'} for ${status}`)
    })
  }
  await check('I.create-500-no-note-controls-enabled', async () => {
    await twoPages()
    mock.creates = [500]
    await start().click()
    await p.locator('[role=alert]', { hasText: T2.unavailable }).waitFor()
    expect(await p.getByText(T.ambiguity).count() === 0, 'ambiguity note shown for a failure after the upload')
    const enabled = await p.evaluate(() => !document.querySelector('.page-list__pick input').disabled && !document.querySelector('[aria-label="Xóa trang 1"]').disabled)
    expect(enabled, 'page controls still disabled after a failed review')
  })
  // Review fix (Task 23 M1): an invalid single-file pick (.docx) after a create-review failure must not reset the pending retry:
  // the retry keeps the contract (no second upload) and resends the same Idempotency-Key (no second paid review).
  await check('I.invalid-file-after-create-failure-keeps-retry', async () => {
    await twoPages()
    const up = calls.upload, created = calls.create
    mock.creates = [500]
    await start().click()
    await p.locator('[role=alert]', { hasText: T2.unavailable }).waitFor()
    await p.locator('.contract-review__pick-file input[type=file]').setInputFiles({ name: 'hop-dong.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', buffer: Buffer.from('PK fake docx') })
    await p.locator('.contract-review__validation').waitFor()
    expect((await start().textContent()).includes('Thử lại'), `retry lost after an invalid pick: start reads "${await start().textContent()}"`)
    expect(await rows().count() === 2, 'pages lost after an invalid pick')
    await start().click()
    await reviewScreen()
    const keys = calls.keys.slice(-2)
    expect(calls.upload === up + 1 && calls.create === created + 2 && keys[0] && keys[0] === keys[1], `upload ${calls.upload - up}, create ${calls.create - created}, keys ${keys}`)
  })
  // Same, after an upload whose outcome is unknown (network error + ambiguity note): the invalid pick keeps "Thử lại" and the
  // note; the retry sends the same prepared File (no page re-encoded, same bytes) and uses the Idempotency-Key minted at the
  // first Start (crypto.randomUUID is wrapped in the page: in this flow it only mints review keys).
  await check('I.invalid-file-after-ambiguous-upload-keeps-retry', async () => {
    await twoPages()
    await p.evaluate(() => {
      window.__uuids = []
      const original = crypto.randomUUID.bind(crypto)
      crypto.randomUUID = () => { const value = original(); window.__uuids.push(value); return value }
      window.__uploads.length = 0
    })
    const created = calls.create
    mock.uploads = ['abort']
    await start().click()
    await p.locator('[role=alert]', { hasText: T2.network }).waitFor()
    const encodes = await prepEncodes()
    const minted = await p.evaluate(() => [...window.__uuids])
    expect(minted.length === 1, `keys minted at the first Start: ${minted.length}`)
    await p.locator('.contract-review__pick-file input[type=file]').setInputFiles({ name: 'hop-dong.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', buffer: Buffer.from('PK fake docx') })
    await p.locator('.contract-review__validation').waitFor()
    expect((await start().textContent()).includes('Thử lại'), `retry lost after an invalid pick: start reads "${await start().textContent()}"`)
    expect(await p.getByText(T.ambiguity).isVisible(), 'ambiguity note lost after an invalid pick')
    await start().click()
    await reviewScreen()
    const [first, second] = await uploads()
    expect(first && second && first.sha256 === second.sha256 && first.fileName === second.fileName, `retry sent another file: ${JSON.stringify([first, second])}`)
    expect(await prepEncodes() === encodes, `retry re-encoded pages (${encodes} -> ${await prepEncodes()})`)
    expect(calls.create === created + 1 && calls.keys.at(-1) === minted[0], `create ${calls.create - created}, key ${calls.keys.at(-1)} vs minted ${minted[0]}`)
    expect(await p.evaluate(() => window.__uuids.length) === 1, 'a new Idempotency-Key was minted for the retry')
  })
  // Contrast: a VALID different file (single PDF) after a create failure replaces the pages and starts a fresh attempt.
  await check('I.valid-file-after-create-failure-starts-fresh', async () => {
    await twoPages()
    const up = calls.upload, created = calls.create
    mock.creates = [500]
    await start().click()
    await p.locator('[role=alert]', { hasText: T2.unavailable }).waitFor()
    const oldKey = calls.keys.at(-1)
    dialogs.length = 0
    await p.locator('.contract-review__pick-file input[type=file]').setInputFiles({ name: 'hop-dong-khac.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 other') })
    await p.locator('.contract-review__file-details strong').waitFor()
    expect(dialogs.includes('Thay thế các trang đã chọn?'), `dialogs ${JSON.stringify(dialogs)}`)
    expect(await rows().count() === 0, 'pages kept after replacing them with a file')
    expect((await start().textContent()).includes('Bắt đầu rà soát') && await p.locator('[role=alert]', { hasText: T2.unavailable }).count() === 0, `old error kept: start reads "${await start().textContent()}"`)
    expect(!(await ack().isChecked()) && await start().isDisabled(), 'acknowledgement not reset for the new file')
    await ack().check()
    await start().click()
    await reviewScreen()
    expect(calls.upload === up + 2 && calls.create === created + 2 && calls.keys.at(-1) !== oldKey, `upload ${calls.upload - up}, create ${calls.create - created}, same key ${calls.keys.at(-1) === oldKey}`)
  })
  // Review fix (Task 23 M3): with the sticky bar at its tallest (error + ambiguity note), a focused page-row control is
  // scrolled clear of the bar, not left hidden under it. KEYBOARD focus (Shift+Tab to the previous control, scroll back to the
  // top, Tab): the scroll applies to keyboard focus only; pointer presses must not scroll (multi-page-pointer.check.js).
  await check('I.focused-row-control-clear-of-bottom-bar', async () => {
    await twoPages()
    mock.uploads = [503]
    await start().click()
    await p.getByText(T.ambiguity).waitFor()
    const hidden = []
    for (const name of ['Xem lớn trang 1', 'Xóa trang 1', 'Xem lớn trang 2', 'Xóa trang 2', 'Chuyển trang 2 lên trước']) {
      await p.getByRole('button', { name, exact: true }).focus()
      await p.keyboard.press('Shift+Tab')
      await p.evaluate(() => { document.querySelector('.contract-review').scrollTop = 0 })
      await p.keyboard.press('Tab')
      const focused = await p.evaluate(() => document.activeElement?.getAttribute('aria-label'))
      expect(focused === name, `Tab did not reach "${name}" (focus on "${focused}")`)
      const gap = await p.evaluate((n) => [...document.querySelectorAll('button')].find((b) => b.getAttribute('aria-label') === n).getBoundingClientRect().bottom
        - document.querySelector('.contract-review__bottom').getBoundingClientRect().top, name)
      if (gap > 1) hidden.push(`${name} ${Math.round(gap)}px`)
    }
    expect(hidden.length === 0, `focused controls under the bottom bar: ${hidden.join('; ')}`)
  })
  await check('I.edit-after-error-new-file', async () => {
    await twoPages()
    await p.evaluate(() => { window.__uploads.length = 0 })
    mock.uploads = [503]
    await start().click()
    await p.locator('.contract-review__bottom [role=alert]').waitFor()
    await p.getByRole('button', { name: 'Chuyển trang 2 lên trước' }).click()
    await start().click()
    await reviewScreen()
    const [first, second] = await uploads()
    expect(first && second && first.sha256 !== second.sha256, 'an edited page list re-sent the old PDF')
  })
  await check('I.polling-failure-retry-same-file', async () => {
    await twoPages()
    const up = calls.upload, created = calls.create
    mock.gets = [404]
    await start().click()
    await p.locator('[role=alert]', { hasText: T2.notFound }).waitFor()
    expect(await rows().count() === 2, 'pages dropped while the review is not terminal')
    await start().click()
    await reviewScreen()
    const keys = calls.keys.slice(-2)
    expect(calls.upload === up + 1 && calls.create === created + 2 && keys[0] && keys[0] === keys[1], `upload ${calls.upload - up}, create ${calls.create - created}, keys ${keys}`)
  })
  // CHAINED: continues the review opened by I.polling-failure-retry-same-file (its status screen); fails if that one failed.
  await check('I.terminal-review-releases-sources', async () => {
    mock.review = 'failed-pipeline' // continue the review above to a terminal status (next poll, about 3 s)
    await p.getByRole('heading', { name: 'Không thể hoàn tất' }).waitFor({ timeout: 20_000 })
    const s = await stats()
    const blobImages = await p.evaluate(() => document.querySelectorAll('img[src^="blob:"]').length)
    expect(s.liveObjectUrls === 0 && s.liveCanvases === 0 && blobImages === 0, `after terminal status: ${JSON.stringify(s)}, blob images ${blobImages}`)
    await p.getByRole('button', { name: 'Quay lại', exact: true }).click()
    await p.locator('.page-list').waitFor()
    expect(await rows().count() === 0 && !(await ack().isChecked()), 'Back after a terminal review did not leave an empty, unchecked screen')
  })

  // J. Nothing written to persistent storage after all of the above (only the mock Supabase session key may exist).
  await check('J.no-storage-residue', async () => {
    const found = await p.evaluate(async () => {
      const bad = /data:image|blob:|%PDF|JVBERi|\/9j\/|iVBORw0KGgo/
      const out = []
      for (const [name, store] of [['localStorage', localStorage], ['sessionStorage', sessionStorage]]) {
        for (let i = 0; i < store.length; i += 1) {
          const key = store.key(i), value = store.getItem(key) ?? ''
          if (name === 'localStorage' && key === 'sb-sbmock-auth-token') { if (bad.test(value)) out.push(`${name}:${key} has file data`); continue }
          out.push(`${name}:${key}${bad.test(key + value) ? ' (file data)' : ''}`)
        }
      }
      const unchecked = []
      if (typeof indexedDB.databases === 'function') for (const db of await indexedDB.databases()) out.push(`indexedDB:${db.name}`)
      else unchecked.push('IndexedDB (indexedDB.databases() not available in this engine)')
      if (self.caches) for (const key of await caches.keys()) out.push(`caches:${key}`)
      else unchecked.push('Cache API (caches not exposed)')
      return { out, unchecked }
    })
    notes.storageUnchecked = found.unchecked
    expect(found.out.length === 0, `storage: ${found.out.join(', ')}`)
  })
  // Parts of J the engine could not enumerate are reported, not passed silently.
  if (notes.storageUnchecked?.length) results['J.storage-enumeration-complete'] = `N/A (${notes.storageUnchecked.join('; ')})`
  else await check('J.storage-enumeration-complete', async () => expect(Array.isArray(notes.storageUnchecked), 'storage check did not run'))

  notes.unexpectedRequests = calls.unexpected
  notes.consoleErrors = consoleErrors.slice(0, 10)
  await p.close()
  return JSON.stringify({ check: 'multi-page-lifecycle', ...summarize(), engine, version, strictMode: 'dev server renders <StrictMode> (src/main.tsx)', results, notes }, null, 1)
}
