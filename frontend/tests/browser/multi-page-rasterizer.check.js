// Task 19 browser check (3/3): the real rasterizer in the engine (EXIF, transparency, huge, sparse/white pages), missing canvas
// capabilities (legacy path), and the five-page worst case (K, L, O). Not part of `node --test`.
// DESKTOP ENGINE EMULATION ONLY (Chromium / WebKit via Playwright): never evidence for a physical Android or iOS device
// (memory limits, decode speed and EXIF handling on phones are Task 22).
// The worst-case set is NOT committed; generate it outside the repo first and pass its folder (default below):
//   PYTHON_DOTENV_DISABLED=1 <backend .venv python> -I tests/fixtures/make_page_fixtures.py --worst-case %TEMP%/t19-worst
//   then set CONFIG.worstDir in the prelude to that folder (a missing folder reports O as N/A). run-code sees no earlier
//   globalThis and no environment variables, so the CONFIG block at the top of the prelude is the only override for paths.
// Same dev server/mocks as multi-page-input.check.js:
//   cd frontend && VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \n//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome   (or: playwright-cli close-all && playwright-cli open --browser=webkit)
//   playwright-cli run-code --filename=tests/browser/multi-page-rasterizer.check.js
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
  const WORST = CONFIG.worstDir

  // L. The production rasterizer (rasterizer.ts, createCanvasRasterizer) on real fixtures and in-page images.
  await openReview()
  const sparse = (await image('sparse.jpg', 2480, 3508, 'sparse')).buffer.toString('base64')
  const white = (await image('white.jpg', 2000, 2600, 'white')).buffer.toString('base64')
  const raster = await p.evaluate(async ({ fixtures, generated }) => {
    const { createCanvasRasterizer } = await import('/src/features/contract-review/pages/rasterizer.ts')
    const { resourceStats } = await import('/src/features/contract-review/pages/resourceStats.ts')
    const rasterizer = createCanvasRasterizer()
    const options = { maxLongEdge: 2600, maxPixels: 5_500_000, quality: 0.85 }
    const base = { ...resourceStats }
    // Decodes the produced JPEG (no EXIF) and measures: ink centroid (fractions), top-left pixel, darkest luminance.
    const inspect = async (blob) => {
      const url = URL.createObjectURL(blob)
      try {
        const img = new Image()
        img.src = url
        await img.decode()
        const canvas = document.createElement('canvas')
        canvas.width = img.naturalWidth; canvas.height = img.naturalHeight
        const ctx = canvas.getContext('2d')
        ctx.drawImage(img, 0, 0)
        const { data, width, height } = ctx.getImageData(0, 0, canvas.width, canvas.height)
        let n = 0, sx = 0, sy = 0, darkest = 255
        for (let i = 0; i < data.length; i += 4) {
          const l = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2]
          if (l < darkest) darkest = l
          if (l < 100) { const p = i / 4; n += 1; sx += p % width; sy += Math.floor(p / width) }
        }
        canvas.width = 0; canvas.height = 0
        return { centroid: n ? [sx / n / width, sy / n / height] : null, corner: [...data.subarray(0, 4)], darkest: Math.round(darkest) }
      } finally { URL.revokeObjectURL(url) }
    }
    const out = {}
    const run = async (name, file) => {
      const t0 = performance.now()
      try {
        const r = await rasterizer.rasterize(file, options)
        out[name] = { size: r.size, sourceSize: r.sourceSize, jpegBytes: r.jpeg.size, ms: Math.round(performance.now() - t0), ...(await inspect(r.jpeg)) }
      } catch (error) { out[name] = { error: `${error.name}:${error.code ?? error.message}`, ms: Math.round(performance.now() - t0) } }
    }
    for (const name of fixtures) {
      const bytes = await (await fetch(`/tests/fixtures/pages/${name}`)).arrayBuffer()
      await run(name, new File([bytes], name, { type: name.endsWith('.png') ? 'image/png' : 'image/jpeg' }))
    }
    for (const [name, b64] of Object.entries(generated)) await run(name, new File([Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))], name, { type: 'image/jpeg' }))
    return { out, base, after: { ...resourceStats } }
  }, { fixtures: [1, 2, 3, 4, 5, 6, 7, 8].map((n) => `orientation-${n}.jpg`).concat(['transparent.png', 'huge-6000x4000.jpg']), generated: { sparse, white } })
  notes.rasterizer = raster.out

  await check('L.exif-orientation-1-8', async () => {
    const bad = [1, 2, 3, 4, 5, 6, 7, 8].map((n) => [n, raster.out[`orientation-${n}.jpg`]])
      .filter(([, r]) => !(r.size?.width === 400 && r.size?.height === 240 && r.sourceSize?.width === 400 && r.sourceSize?.height === 240 && r.centroid && r.centroid[0] < 0.5 && r.centroid[1] < 0.5))
    expect(bad.length === 0, `wrong orientation: ${JSON.stringify(bad)}`)
  })
  await check('L.transparent-png-white', async () => {
    const r = raster.out['transparent.png']
    expect(r.corner && r.corner.slice(0, 3).every((v) => v >= 250), `pixel (0,0) ${JSON.stringify(r.corner ?? r.error)}`)
  })
  await check('L.huge-24mpx-downscaled', async () => {
    const r = raster.out['huge-6000x4000.jpg']
    expect(r.size && Math.max(r.size.width, r.size.height) <= 2600 && r.size.width * r.size.height <= 5_500_000, `size ${JSON.stringify(r.size ?? r.error)}`)
    expect(r.sourceSize?.width === 6000 && r.sourceSize?.height === 4000, `sourceSize ${JSON.stringify(r.sourceSize)}`)
  })
  await check('L.sparse-page-not-blank', async () => {
    const r = raster.out.sparse
    expect(!r.error && r.darkest < 200, `sparse page: ${JSON.stringify(r)}`)
  })
  await check('L.uniform-white-not-blank', async () => {
    expect(!raster.out.white.error, `white page rejected: ${JSON.stringify(raster.out.white)}`)
  })
  await check('L.counters-baseline', async () => {
    expect(raster.after.liveObjectUrls === raster.base.liveObjectUrls && raster.after.liveCanvases === raster.base.liveCanvases, `${JSON.stringify(raster.base)} -> ${JSON.stringify(raster.after)}`)
  })

  // K. Without HTMLCanvasElement.prototype.toBlob: no multi-page controls; the legacy single-file inputs upload the original file.
  await check('K.no-toBlob-legacy-path', async () => {
    const png = await fixture('transparent.png'), jpg = await fixture('tiny-300x200.jpg')
    for (const [input, file] of [['.contract-review__pick-file input', jpg], ['.contract-review__scan-file input', png]]) {
      await p.evaluate(() => { window.name = 'no-toBlob'; window.__uploads.length = 0 }) // read by the init script on the next load
      await p.goto(`${APP}/ai-review`)
      await p.getByRole('heading', { level: 1, name: 'Rà soát hợp đồng bằng AI' }).waitFor()
      expect(await p.evaluate(() => typeof HTMLCanvasElement.prototype.toBlob) === 'undefined', 'toBlob not removed')
      expect(await p.locator('.page-list').count() === 0, 'multi-page controls shown without toBlob')
      expect(await p.getByText(T.unsupported).isVisible(), 'UNSUPPORTED_MULTI_PAGE_TEXT not shown')
      expect(await p.locator('.contract-review__scan-file').isVisible(), 'legacy "Chụp ảnh" missing')
      await p.locator(input).setInputFiles(file)
      expect(await p.locator('.contract-review__file-details strong').textContent() === file.name, `${input}: file not selected`)
      await ack().check()
      await start().click()
      await reviewScreen()
      const [u] = await uploads()
      expect(u && u.sha256 === await shaOf(file.buffer) && u.fileName === file.name && u.fileType === file.mimeType, `${input}: uploaded ${JSON.stringify(u)}`)
    }
    await p.evaluate(() => { window.name = '' })
  })

  // O. Worst case: five 12 MP hard-to-compress JPEGs -> a valid PDF <= 20 MiB, or the visible too-large failure with no upload.
  // Also measured (not asserted): how long "Đang dừng…" lasts when stopping while a 108 MP page is being prepared.
  await check('O.worst-case-five-12mp', async () => {
    await p.evaluate(() => { window.name = ''; window.__uploads.length = 0 })
    await openReview()
    const files = [1, 2, 3, 4, 5].map((n) => `${WORST}noise-${n}.jpg`)
    try { await gallery().setInputFiles(files) } catch { throw new Error('WORST-SET-MISSING') }
    const t0 = Date.now()
    await settle(5, 300_000)
    notes.worstThumbnailsMs = Date.now() - t0
    const base = await stats()
    await ack().check()
    const up = calls.upload
    const t1 = Date.now()
    await start().click()
    // The losing branches keep waiting (up to 300 s) after the race settles: each swallows its own late rejection so nothing
    // surfaces as an unhandled rejection after p.close(); a race where every branch times out resolves to 'timeout'.
    const outcome = await Promise.race([
      reviewScreen().then(() => 'uploaded', () => 'timeout'),
      p.locator('[role=alert]', { hasText: T.pdfTooLarge }).waitFor({ timeout: 300_000 }).then(() => 'too-large', () => 'timeout'),
      p.locator('.contract-review__bottom [role=alert]').waitFor({ timeout: 300_000 }).then(async () => `error: ${await alerts().catch(() => '?')}`, () => 'timeout'),
    ])
    notes.worstCase = { outcome, prepareMs: Date.now() - t1 }
    if (outcome === 'uploaded') {
      const pdf = await parsePdf(0)
      notes.worstCase.pdfBytes = pdf.bytes
      notes.worstCase.pdfMiB = +(pdf.bytes / 1048576).toFixed(2)
      notes.worstCase.pages = pdf.pages.map(({ width, height }) => `${width}x${height}`)
      expect(calls.upload === up + 1 && pdf.bytes <= 20 * 1048576 && pdf.count === 5 && pdf.info && pdf.catalogKeys.length === 0 && pdf.pages.every((x) => x.images === 1 && x.dct), `pdf ${JSON.stringify(notes.worstCase)}`)
    } else {
      expect(outcome === 'too-large', `unexpected outcome ${outcome}`)
      await p.waitForTimeout(500)
      expect(calls.upload === up && await rows().count() === 5, `uploads ${calls.upload - up}, rows ${await rows().count()}`)
    }
    const s = await stats()
    expect(s.liveObjectUrls === base.liveObjectUrls && s.liveCanvases === 0, `resourceStats ${JSON.stringify(s)} vs ${JSON.stringify(base)}`)
  })
  if (results['O.worst-case-five-12mp'].includes('WORST-SET-MISSING')) results['O.worst-case-five-12mp'] = `N/A (worst-case set missing at ${WORST})`

  await check('O.measure-stop-with-108mpx-page', async () => {
    await openReview()
    await gallery().setInputFiles([`${FIX_DIR}huge-12000x9000.jpg`, `${FIX_DIR}tiny-300x200.jpg`])
    const t0 = Date.now()
    await settle(2, 300_000)
    notes.huge108 = { thumbnailsMs: Date.now() - t0, problem: await rows().first().locator('.page-list__problem').count() > 0 }
    if (notes.huge108.problem) throw new Error('HUGE108-UNDECODED')
    await ack().check()
    const up = calls.upload
    // Deterministic Stop window: every toBlob waits for __release(), so a preparation that reaches the encode step cannot finish
    // before Stop is tapped. A preparation that fails BEFORE it (canvas/draw failure of the 108 MP page) shows an alert instead of
    // the Stop button; that is reported N/A below instead of timing out (the earlier intermittent WebKit failure).
    await p.evaluate(() => window.__hold())
    await start().click()
    const outcome = await Promise.race([
      stop().waitFor({ timeout: 30_000 }).then(() => 'stop'),
      p.locator('[role=alert]').first().waitFor({ timeout: 30_000 }).then(() => 'alert'),
    ]).catch(() => 'neither')
    if (outcome !== 'stop') {
      notes.huge108.failedFast = `${outcome}: ${await alerts()}`
      await p.evaluate(() => window.__release())
      throw new Error('HUGE108-FAST-FAIL')
    }
    await p.waitForTimeout(650)
    await stop().click()
    const t1 = Date.now()
    await p.evaluate(() => window.__release())
    await p.waitForFunction(() => document.querySelector('.contract-review__start')?.textContent.trim() === 'Bắt đầu rà soát', null, { timeout: 300_000 })
    notes.huge108.settlingMs = Date.now() - t1
    await p.waitForTimeout(300)
    expect(calls.upload === up && (await stats()).liveCanvases === 0, `uploads ${calls.upload - up}, ${JSON.stringify(await stats())}`)
  })
  // Nothing to measure when the engine cannot decode the 108 MP page (it becomes an error row): reported, not passed.
  if (results['O.measure-stop-with-108mpx-page'].includes('HUGE108-FAST-FAIL')) results['O.measure-stop-with-108mpx-page'] = `N/A (the 108 MP preparation failed before the Stop window: ${notes.huge108?.failedFast}; no preparation to stop)`
  if (results['O.measure-stop-with-108mpx-page'].includes('HUGE108-UNDECODED')) results['O.measure-stop-with-108mpx-page'] = 'N/A (the engine could not decode the 108 MP page: error row, no preparation to stop)'

  notes.unexpectedRequests = calls.unexpected
  notes.consoleErrors = consoleErrors.slice(0, 10)
  await p.close()
  return JSON.stringify({ check: 'multi-page-rasterizer', ...summarize(), engine, version, strictMode: 'dev server renders <StrictMode> (src/main.tsx)', results, notes }, null, 1)
}
