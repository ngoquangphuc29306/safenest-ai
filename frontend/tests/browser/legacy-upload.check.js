// Task 20 browser check: LEGACY upload regression (gate G-REGRESSION evidence). Not part of `node --test`.
// The single-PDF / single-image upload paths ("Chọn tệp", drag-and-drop, single camera shot) must behave as before the feature,
// apart from the owner-approved data acknowledgement. The SAME script runs on the feature branch (acknowledgement ticked) and on the
// pre-feature baseline commit f833501 (no acknowledgement: CONFIG.baseline = true); every expectation is a constant in EXPECT that
// the baseline run was verified against, so a PASS on both servers means "identical to baseline" for the asserted facts.
// DESKTOP ENGINE EMULATION ONLY (Chromium / WebKit via Playwright): never evidence for a physical Android or iOS device.
// Every request is mocked in the browser (synthetic Supabase session + API answers); nothing reaches Supabase or the backend.
//   cd frontend && VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort        (baseline worktree: --port 5183)
//   playwright-cli open --browser=chrome   (or: playwright-cli close-all && playwright-cli open --browser=webkit)
//   playwright-cli run-code --filename=tests/browser/legacy-upload.check.js
// Returns JSON: { summaryLine, summary: { pass, fail, na }, engine, version, results: { name: PASS | FAIL: why | N/A (why) }, notes }.
async page => {
  // ---------- CONFIG: the only way to override (run-code scripts do not see globalThis or env) ----------
  const CONFIG = {
    app: 'http://localhost:5182', // dev server of the tree under test (baseline worktree: http://localhost:5183)
    baseline: false, // true on f833501: no acknowledgement checkbox, no multi-page input
  }
  // ---------- EXPECT: the baseline (f833501) behaviour, each value observed on the baseline run ----------
  const EXPECT = {
    accept: 'application/pdf,image/jpeg,image/png,.pdf,.jpg,.jpeg,.png',
    invalidType: 'Vui lòng chọn tệp PDF, JPG hoặc PNG.',
    empty: 'Tệp đang trống. Vui lòng chọn tệp khác.',
    tooLarge: 'Tệp vượt quá giới hạn 20 MiB.',
    networkError: 'Không kết nối được máy chủ SafeNest. Vui lòng kiểm tra mạng rồi thử lại.',
    serviceError: 'Dịch vụ tạm thời không khả dụng. Vui lòng thử lại sau.',
    sizeLine: { pdf: '1 KB · Tải lên bảo mật khi bắt đầu', jpg: '4 KB · Tải lên bảo mật khi bắt đầu', png: '1 KB · Tải lên bảo mật khi bắt đầu' },
    statusSequence: ['Chọn một tệp hợp đồng để bắt đầu.', 'Tệp sẽ được tải lên bảo mật khi bạn bắt đầu rà soát.', 'Đang tải hợp đồng lên bảo mật…', 'Đang tạo yêu cầu rà soát. Vui lòng chờ trong giây lát…'],
    sequence: ['POST /api/v1/contracts', 'POST /api/v1/contracts/:cid/reviews', 'GET /api/v1/reviews/:rid'], // exactly one poll within the capture window
    busyStart: { ariaBusy: 'true', ariaDisabled: 'true', text: 'Đang xử lý…' },
    idleStart: { ariaBusy: 'false', ariaDisabled: null, text: 'Bắt đầu rà soát' },
  }
  const AMBIGUITY = 'Chưa xác nhận được kết quả tải lên.'
  const APP = CONFIG.app
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const FIXTURES = '/tests/fixtures/pages/' // served by the dev server of the tree under test
  const browser = page.context().browser()
  const engine = browser?.browserType().name() ?? 'unknown'
  const results = {}, notes = {}
  const expect = (ok, message) => { if (!ok) throw new Error(message) }
  const check = async (name, fn) => {
    try { await fn(); results[name] = 'PASS' }
    catch (error) { results[name] = `FAIL: ${String(error?.message ?? error).slice(0, 500)}` }
  }
  const na = (name, why) => { results[name] = `N/A (${why})` }
  const summarize = () => {
    const values = Object.values(results)
    const summary = { pass: values.filter((v) => v === 'PASS').length, fail: values.filter((v) => v.startsWith('FAIL')).length, na: values.filter((v) => v.startsWith('N/A')).length }
    return { summary, summaryLine: `${engine} ${browser?.version()} (${CONFIG.baseline ? 'BASELINE f833501' : 'FEATURE'}): ${summary.pass} PASS, ${summary.fail} FAIL, ${summary.na} N/A of ${values.length}` }
  }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'tenant@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const CID = '11111111-1111-4111-8111-111111111111', RID = '22222222-2222-4222-8222-222222222222'
  // mock.uploads / mock.creates: queued one-shot answers ('abort' or an HTTP status); empty queue = success.
  const mock = { uploads: [], creates: [], review: 'processing', holdUpload: false, delay: 0 }
  const calls = { upload: 0, create: 0, keys: [], multipart: [], uploadHeaders: [], log: [], unexpected: [] }
  let releaseUpload = () => {}
  const json = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const fail = (route, answer) => answer === 'abort' ? route.abort('failed').catch(() => {}) : json(route, answer, { error: { code: answer === 503 ? 'SERVICE_UNAVAILABLE' : 'X', message: 'x' } })
  const parseMultipart = (req) => {
    const type = req.headers()['content-type'] || ''
    const boundary = /boundary=(.+)$/.exec(type)?.[1]
    const body = req.postDataBuffer()
    if (!boundary || !body) return { type, parts: null }
    const parts = body.toString('latin1').split(`--${boundary}`).slice(1).filter((part) => !part.startsWith('--'))
      .map((part) => ({ name: /name="([^"]*)"/.exec(part)?.[1], filename: /filename="([^"]*)"/.exec(part)?.[1], type: /\r\nContent-Type: ([^\r\n]+)/i.exec(part)?.[1] }))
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
    calls.log.push(`${req.method()} ${path.replace(CID, ':cid').replace(RID, ':rid')}`)
    if (path === '/api/v1/contracts' && req.method() === 'POST') {
      calls.upload += 1
      calls.multipart.push(parseMultipart(req))
      calls.uploadHeaders.push(Object.keys(req.headers()))
      if (mock.delay) await new Promise((resolve) => setTimeout(resolve, mock.delay))
      if (mock.holdUpload) await new Promise((resolve) => { releaseUpload = resolve })
      const answer = mock.uploads.shift()
      if (answer !== undefined) return fail(route, answer)
      return json(route, 201, { contract_id: CID, original_filename: 'x.pdf', detected_content_type: 'application/pdf', size_bytes: 2048 })
    }
    if (path === '/api/v1/rooms') return json(route, 200, { items: [], has_more: false })
    if (path === `/api/v1/contracts/${CID}/reviews` && req.method() === 'POST') {
      calls.create += 1
      calls.keys.push(req.headers()['idempotency-key'])
      if (mock.delay) await new Promise((resolve) => setTimeout(resolve, mock.delay))
      const answer = mock.creates.shift()
      if (answer !== undefined) return fail(route, answer)
      return json(route, 202, { review_id: RID, contract_id: CID, status: 'queued' })
    }
    if (path === `/api/v1/reviews/${RID}`) return json(route, 200, { ...reviewFixtures[mock.review], review_id: RID, contract_id: CID })
    calls.unexpected.push(`${req.method()} ${path}`)
    return json(route, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
  })

  // Test-side instrumentation, installed before the app runs on every load of the test page:
  //  - fetch wrapper: for a FormData body with `file`, records the File's name/type/size/lastModified/SHA-256 and every form key;
  //  - capture-phase `change` / `drop` listeners: the File the page itself received (before the app resets the input);
  //  - window.__watchStatus(): records every distinct text of the status region (role=status inside .contract-review__bottom).
  const instrument = () => {
    if (window.__instrumented) return
    window.__instrumented = true
    const sha256 = async (buffer) => [...new Uint8Array(await crypto.subtle.digest('SHA-256', buffer))].map((b) => b.toString(16).padStart(2, '0')).join('')
    window.__sha256 = sha256
    window.__uploads = []
    window.__picked = []
    const originalFetch = window.fetch
    window.fetch = async function (input, init) {
      const body = init?.body
      if (body instanceof FormData && body.has('file')) {
        const file = body.get('file')
        window.__uploads.push({ method: init.method, keys: [...body.keys()], fileName: file.name, fileType: file.type, fileSize: file.size,
          lastModified: file.lastModified, sha256: await sha256(await file.arrayBuffer()) })
      }
      return originalFetch.call(this, input, init)
    }
    const record = (file) => {
      if (!file) return
      const entry = { name: file.name, size: file.size, type: file.type, lastModified: file.lastModified, sha256: null }
      window.__picked.push(entry)
      file.arrayBuffer().then(sha256).then((hex) => { entry.sha256 = hex })
    }
    document.addEventListener('change', (event) => { if (event.target instanceof HTMLInputElement && event.target.type === 'file') record(event.target.files?.[0]) }, true)
    document.addEventListener('drop', (event) => record(event.dataTransfer?.files?.[0]), true)
    window.__watchStatus = () => {
      window.__statusSeq = []
      const read = () => document.querySelector('.contract-review__bottom [role=status]')?.textContent ?? null
      const push = () => { const t = read(); if (t !== null && window.__statusSeq.at(-1) !== t) window.__statusSeq.push(t) }
      push()
      new MutationObserver(push).observe(document.body, { subtree: true, childList: true, characterData: true })
    }
    // A drop with a DataTransfer carrying one File made from base64 bytes, on the upload section.
    window.__drop = (name, type, base64, lastModified) => {
      const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0))
      const transfer = new DataTransfer()
      transfer.items.add(new File([bytes], name, { type, lastModified }))
      document.querySelector('.contract-review__upload').dispatchEvent(new DragEvent('drop', { dataTransfer: transfer, bubbles: true, cancelable: true }))
    }
  }

  const p = await page.context().newPage()
  const consoleErrors = []
  p.on('console', (message) => { if (message.type() === 'error' && !/interactive-widget|Failed to load resource/.test(message.text())) consoleErrors.push(message.text().slice(0, 200)) })
  p.on('pageerror', (error) => consoleErrors.push(`pageerror: ${String(error).slice(0, 200)}`))
  const requests = []
  p.on('request', (request) => requests.push(request.url()))
  p.on('dialog', (dialog) => { dialog.accept().catch(() => {}) })
  await p.addInitScript(instrument)
  await p.goto(`${APP}/`)
  await p.evaluate((value) => localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)), session)
  reviewFixtures = await p.evaluate(async () => {
    const module = await import('/src/features/contract-review/devPreviewData.ts')
    return Object.fromEntries(module.devScenarios.map((scenario) => [scenario.id, scenario.review]))
  })
  await p.setViewportSize({ width: 390, height: 844 })
  // The landing page (`/`) is SafeRoom, which fetches rooms once its modules have loaded: wait for that request here (cold servers
  // load slowly) so it cannot land inside a later capture. Tolerant: a landing page that never asks is fine.
  await p.reload().catch(() => {})
  await p.waitForLoadState('networkidle').catch(() => {})

  const legacyInput = () => p.locator('input[type=file]').first()
  const cameraInput = () => p.locator(CONFIG.baseline ? '.contract-review__scan-file input[type=file]' : '.page-list__capture input[type=file]')
  const start = () => p.locator('.contract-review__start')
  const ack = () => p.locator('.data-notice input[type=checkbox]')
  const alerts = async () => (await p.locator('[role=alert]').allTextContents()).join(' | ')
  const openReview = async () => {
    mock.uploads = []; mock.creates = []; mock.review = 'processing'; mock.holdUpload = false; mock.delay = 0
    await p.goto(`${APP}/ai-review`)
    await p.getByRole('heading', { level: 1, name: 'Rà soát hợp đồng bằng AI' }).waitFor()
    await p.waitForLoadState('networkidle')
    // Capture starts only now: anything still in flight from the previous page (on a cold server the landing page's SafeRoom
    // `GET /api/v1/rooms`, issued by src/features/safe-room/SafeRoom.tsx, which is not part of the upload flow) is already logged and dropped.
    calls.upload = 0; calls.create = 0; calls.keys = []; calls.multipart = []; calls.uploadHeaders = []; calls.log = []; calls.unexpected = []
    await p.evaluate(() => { window.__uploads.length = 0; window.__picked.length = 0; window.__watchStatus() })
  }
  const tick = async () => { if (!CONFIG.baseline) await ack().check() }
  const toBase64 = (buffer) => buffer.toString('base64')
  const shaOf = (buffer) => p.evaluate((b64) => window.__sha256(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)).buffer), toBase64(buffer))
  const fixture = async (file, mimeType) => {
    const base64 = await p.evaluate(async (url) => {
      const bytes = new Uint8Array(await (await fetch(url)).arrayBuffer()); let s = ''
      for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000))
      return btoa(s)
    }, FIXTURES + file)
    return { name: file, mimeType, buffer: Buffer.from(base64, 'base64') }
  }
  // A minimal valid one-page PDF (correct xref offsets), synthetic.
  const makePdf = () => {
    const objects = ['<</Type/Catalog/Pages 2 0 R>>', '<</Type/Pages/Kids[3 0 R]/Count 1>>', '<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>']
    let s = '%PDF-1.4\n'; const offsets = []
    objects.forEach((o, i) => { offsets.push(s.length); s += `${i + 1} 0 obj\n${o}\nendobj\n` })
    const xref = s.length
    s += `xref\n0 4\n0000000000 65535 f \n${offsets.map((o) => `${String(o).padStart(10, '0')} 00000 n \n`).join('')}trailer\n<</Size 4/Root 1 0 R>>\nstartxref\n${xref}\n%%EOF\n`
    return Buffer.from(s, 'latin1')
  }
  const sources = {
    pdf: { name: 'hop-dong-mau.pdf', mimeType: 'application/pdf', buffer: makePdf() },
    jpg: await fixture('orientation-1.jpg', 'image/jpeg'),
    png: await fixture('transparent.png', 'image/png'),
  }
  const startFlow = async () => {
    await tick()
    await start().click()
    await p.getByRole('heading', { name: 'Đang xử lý' }).waitFor({ timeout: 20_000 })
    await p.waitForTimeout(300)
  }
  const card = () => p.locator('section[aria-label="Tệp đã chọn"]')
  const UUID4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
    const NONSTANDARD_HEADER = /^(accept.*|connection|content-.*|host|origin|referer|user-agent|sec-.*|priority|cache-control|pragma|cookie|authorization)$/

  // ---------- 1-3: PDF, JPEG, PNG through "Chọn tệp" and drag-and-drop ----------
  const runs = {}
  for (const kind of ['pdf', 'jpg', 'png']) {
    const src = sources[kind]
    for (const via of ['input', 'drop']) {
      const key = `${kind}.${via}`
      await check(`1.${key}.card-name-and-size`, async () => {
        await openReview()
        notes[`${key}.firstInputAccept`] = await legacyInput().getAttribute('accept')
        if (via === 'input') await legacyInput().setInputFiles(src)
        else await p.evaluate(([n, t, b]) => window.__drop(n, t, b, 1700000000000), [src.name, src.mimeType, toBase64(src.buffer)])
        await card().waitFor({ timeout: 5000 })
        const name = await card().locator('strong').textContent()
        const detail = await card().locator('.contract-review__file-details span').textContent()
        notes[`${key}.cardDetail`] = detail
        expect(name === src.name, `card name ${JSON.stringify(name)}`)
        expect(/^\d+(\.\d)? (KB|MB) · Tải lên bảo mật khi bắt đầu$/.test(detail), `card detail ${JSON.stringify(detail)}`)
        if (EXPECT.sizeLine[kind]) expect(detail === EXPECT.sizeLine[kind], `card detail ${JSON.stringify(detail)}`)
        expect(await start().isDisabled() === !CONFIG.baseline, `start disabled=${await start().isDisabled()} before the acknowledgement (baseline: ${CONFIG.baseline})`)
        runs[key] = { picked: true }
      })
      await check(`2.${key}.upload-flow-request-structure`, async () => {
        expect(runs[key]?.picked, 'no file was picked by the previous check')
        requests.length = 0
        await startFlow()
        const run = runs[key]
        run.log = [...calls.log]; run.mp = calls.multipart; run.keys = [...calls.keys]; run.headers = calls.uploadHeaders
        run.uploads = await p.evaluate(() => window.__uploads); run.picks = await p.evaluate(() => window.__picked)
        run.status = await p.evaluate(() => window.__statusSeq); run.upload = calls.upload; run.create = calls.create
        expect(calls.upload === 1 && calls.create === 1, `uploads ${calls.upload}, creates ${calls.create} (expected exactly 1 each)`)
        expect(calls.unexpected.length === 0, `unexpected requests ${calls.unexpected}`)
        expect(run.uploads.length === 1, `${run.uploads.length} FormData uploads captured in the page`)
        const [u] = run.uploads, srcSha = await shaOf(src.buffer)
        expect(u.fileName === src.name && u.fileType === src.mimeType && u.fileSize === src.buffer.length, `uploaded ${JSON.stringify(u)}`)
        expect(u.sha256 === srcSha, `SHA-256 ${u.sha256} != source ${srcSha}`)
        expect(u.keys.length === 1 && u.keys[0] === 'file', `form fields ${JSON.stringify(u.keys)}`)
        expect(/^multipart\/form-data; boundary=/.test(run.mp[0].type), `content type ${run.mp[0].type}`)
        const extra = run.headers[0].filter((h) => !NONSTANDARD_HEADER.test(h))
        notes[`${key}.uploadHeaderNames`] = [...run.headers[0]].sort()
        expect(extra.length === 0 && run.headers[0].includes('authorization'), `non-standard request headers ${JSON.stringify(extra)}`)
        expect(!requests.some((url) => /pdf-lib/i.test(url)), `pdf-lib requested: ${requests.filter((url) => /pdf-lib/i.test(url))}`)
        expect(requests.some((url) => url.includes('apimock.localhost')), 'request recorder saw no API request (detector broken)')
        expect(run.keys.length === 1 && UUID4.test(run.keys[0]), `Idempotency-Key ${JSON.stringify(run.keys)}`)
        // Exact, not collapsed: the first poll is immediate and the next one is 3 s later (pollReview intervalMs), while the capture
        // ends ~300 ms after the review screen opens, so the count is 1 with the mocked backend (baseline observed: 1).
        expect(JSON.stringify(run.log) === JSON.stringify(EXPECT.sequence), `request sequence ${JSON.stringify(run.log)}`)
      })
      {
        const name = `2.${key}.multipart-part-name-filename-type`
        const mp = runs[key]?.mp?.[0]
        if (mp && mp.parts === null) na(name, `${engine} does not expose the multipart body to page.route; the in-page FormData File name/type/SHA/keys assertions in 2.${key}.upload-flow-request-structure are the substitute`)
        else await check(name, async () => {
          expect(mp, 'no multipart captured')
          const src2 = src
          expect(mp.parts.length === 1 && mp.parts[0].name === 'file' && mp.parts[0].filename === src2.name && mp.parts[0].type === src2.mimeType, `parts ${JSON.stringify(mp.parts)}`)
        })
      }
      await check(`3.${key}.original-file-identity-proxy`, async () => {
        const run = runs[key]
        expect(run?.uploads?.length === 1 && run.picks.length === 1, `captures ${JSON.stringify({ u: run?.uploads?.length, p: run?.picks?.length })}`)
        const [u] = run.uploads, [f] = run.picks
        expect(f.sha256 !== null, 'picked-file SHA not computed')
        expect(f.name === u.fileName && f.size === u.fileSize && f.lastModified === u.lastModified && f.type === u.fileType && f.sha256 === u.sha256,
          `picked ${JSON.stringify(f)} vs uploaded ${JSON.stringify(u)}`)
        if (via === 'drop') expect(f.lastModified === 1700000000000, `lastModified ${f.lastModified}`)
      })
    }
  }
  // Same status-region text sequence for all six runs; recorded for the baseline comparison.
  await check('7.status-region-text-sequence', async () => {
    const seqs = Object.entries(runs).map(([k, r]) => [k, JSON.stringify(r.status)])
    notes.statusSequence = runs['pdf.input']?.status
    expect(seqs.length === 6 && seqs.every(([, s]) => s === seqs[0][1]), `sequences differ: ${JSON.stringify(seqs)}`)
    expect(runs['pdf.input'].status.length >= 3, `status sequence too short to be meaningful: ${seqs[0][1]}`)
    if (EXPECT.statusSequence) expect(seqs[0][1] === JSON.stringify(EXPECT.statusSequence), `status sequence ${seqs[0][1]}`)
  })

  // ---------- 1b: accept attribute of the legacy input ----------
  await check('1.accept-attribute-of-first-file-input', async () => {
    await openReview()
    const accept = await legacyInput().getAttribute('accept')
    expect(accept === EXPECT.accept, `accept ${JSON.stringify(accept)}`)
    expect(await p.locator('input[type=file]').first().evaluate((el) => el.closest('label')?.classList.contains('contract-review__pick-file')), 'first file input is not the "Chọn tệp" label')
    const label = (await p.locator('.contract-review__pick-file').textContent()).trim()
    expect(label === 'Chọn tệp', `pick label ${JSON.stringify(label)}`)
  })

  // ---------- 4: validation parity ----------
  const validation = async (name, file, message) => check(`4.validation-${name}`, async () => {
    await openReview()
    await legacyInput().setInputFiles(file)
    await p.getByRole('alert').filter({ hasText: message }).waitFor({ timeout: 5000 })
    expect((await p.locator('[role=alert]').allTextContents()).join('|') === message, `alerts ${await alerts()}`)
    expect(await start().isDisabled(), 'start enabled after an invalid file')
    expect(await card().count() === 0, 'a file card is shown for an invalid file')
    await p.waitForTimeout(150)
    expect(calls.upload === 0 && calls.create === 0 && calls.log.length === 0, `requests after an invalid file: ${JSON.stringify(calls.log)}`)
    if (!CONFIG.baseline) { await ack().check(); expect(await start().isDisabled(), 'start enabled by the acknowledgement alone') }
  })
  await validation('wrong-type-txt', { name: 'ghi-chu.txt', mimeType: 'text/plain', buffer: Buffer.from('x') }, EXPECT.invalidType)
  await validation('empty-file', { name: 'rong.pdf', mimeType: 'application/pdf', buffer: Buffer.alloc(0) }, EXPECT.empty)
  await validation('over-20-mib', { name: 'lon.pdf', mimeType: 'application/pdf', buffer: Buffer.alloc(20 * 1024 * 1024 + 1, 1) }, EXPECT.tooLarge)

  // ---------- 5: retry parity ----------
  const pdf = sources.pdf
  await check('5.upload-network-error-then-retry-same-bytes', async () => {
    await openReview()
    mock.uploads = ['abort']
    await legacyInput().setInputFiles(pdf)
    await tick()
    await start().click()
    await p.getByRole('alert').filter({ hasText: EXPECT.networkError }).waitFor({ timeout: 10_000 })
    expect((await alerts()) === EXPECT.networkError, `alerts ${await alerts()}`)
    expect(!(await p.locator('main').textContent()).includes(AMBIGUITY), 'multi-page ambiguity note shown in file mode')
    expect((await start().textContent()).trim() === 'Thử lại', `start text ${await start().textContent()}`)
    await p.getByRole('button', { name: 'Thử lại' }).click()
    await p.getByRole('heading', { name: 'Đang xử lý' }).waitFor({ timeout: 20_000 })
    const ups = await p.evaluate(() => window.__uploads), srcSha = await shaOf(pdf.buffer)
    expect(calls.upload === 2 && ups.length === 2, `uploads ${calls.upload}/${ups.length} (expected 2)`)
    expect(ups.every((u) => u.fileName === pdf.name && u.sha256 === srcSha && u.fileType === pdf.mimeType && u.keys.join() === 'file'), `uploads ${JSON.stringify(ups)}`)
    expect(calls.create === 1, `creates ${calls.create}`)
  })
  if (CONFIG.baseline) na('5.no-multi-page-ambiguity-note-in-file-mode', 'baseline has no such note; the string is absent by construction')
  else await check('5.no-multi-page-ambiguity-note-in-file-mode', async () => {
    await openReview()
    mock.uploads = ['abort']
    await legacyInput().setInputFiles(pdf)
    await tick()
    await start().click()
    await p.getByRole('alert').filter({ hasText: EXPECT.networkError }).waitFor({ timeout: 10_000 })
    expect(await p.getByText(AMBIGUITY).count() === 0, 'ambiguity note present after a file-mode network failure')
  })
  await check('5.create-failure-retry-reuses-contract-and-key', async () => {
    await openReview()
    mock.creates = [503]
    await legacyInput().setInputFiles(pdf)
    await tick()
    await start().click()
    await p.getByRole('alert').filter({ hasText: EXPECT.serviceError }).waitFor({ timeout: 10_000 })
    expect((await alerts()) === EXPECT.serviceError, `alerts ${await alerts()}`)
    await p.getByRole('button', { name: 'Thử lại' }).click()
    await p.getByRole('heading', { name: 'Đang xử lý' }).waitFor({ timeout: 20_000 })
    expect(calls.upload === 1, `${calls.upload} uploads (retry must reuse the contract)`)
    expect(calls.create === 2 && calls.keys.length === 2 && UUID4.test(calls.keys[0]) && calls.keys[0] === calls.keys[1], `keys ${JSON.stringify(calls.keys)}`)
  })

  // ---------- 6: legacy camera, one image ----------
  await check('6.single-camera-shot-uploads-original-bytes', async () => {
    await openReview()
    expect(await cameraInput().count() === 1, `camera input count ${await cameraInput().count()}`)
    expect(await cameraInput().getAttribute('capture') === 'environment' && await cameraInput().getAttribute('accept') === 'image/jpeg,image/png', `camera input attributes ${await cameraInput().getAttribute('accept')}`)
    expect(CONFIG.baseline ? (await p.locator('.contract-review__scan-file').textContent()).trim() === 'Chụp ảnh' : (await p.locator('.page-list__capture').textContent()).trim().length > 0, 'camera label')
    requests.length = 0
    await cameraInput().setInputFiles(sources.jpg)
    await tick()
    await start().click()
    await p.getByRole('heading', { name: 'Đang xử lý' }).waitFor({ timeout: 20_000 })
    const [u] = await p.evaluate(() => window.__uploads), srcSha = await shaOf(sources.jpg.buffer)
    expect(calls.upload === 1 && u && u.fileName === 'orientation-1.jpg' && u.fileType === 'image/jpeg' && u.sha256 === srcSha && u.keys.join() === 'file', `uploaded ${JSON.stringify(u)} (uploads ${calls.upload})`)
    expect(!requests.some((url) => /pdf-lib/i.test(url)), 'pdf-lib requested for a single camera shot')
  })

  // ---------- 7: selectors, labels, busy states, cancel ----------
  await check('7.start-label-and-aria-states', async () => {
    await openReview()
    expect(await p.getByRole('button', { name: 'Bắt đầu rà soát' }).count() === 1, 'no "Bắt đầu rà soát" button')
    const state = () => start().evaluate((el) => ({ ariaBusy: el.getAttribute('aria-busy'), ariaDisabled: el.getAttribute('aria-disabled'), text: el.textContent.trim() }))
    const idle = await state()
    expect(JSON.stringify(idle) === JSON.stringify(EXPECT.idleStart), `idle ${JSON.stringify(idle)}`)
    expect(await p.getByRole('button', { name: 'Hủy tải lên' }).count() === 0, 'cancel visible while idle')
    mock.holdUpload = true
    await legacyInput().setInputFiles(pdf)
    await tick()
    const idleTop = await start().evaluate((el) => Math.round(el.getBoundingClientRect().top))
    await start().click()
    await p.getByRole('button', { name: 'Hủy tải lên' }).waitFor()
    const busy = await state()
    notes.busyStart = busy
    expect(JSON.stringify(busy) === JSON.stringify(EXPECT.busyStart), `busy ${JSON.stringify(busy)}`)
    expect(await legacyInput().isDisabled(), 'legacy input not disabled while busy')
    // Stop/Cancel row placement (classified difference ii): record where the cancel button sits relative to Start.
    notes.cancelVsStart = await p.evaluate(() => {
      const c = document.querySelector('.contract-review__cancel').getBoundingClientRect(), s = document.querySelector('.contract-review__start').getBoundingClientRect()
      return { cancelTop: Math.round(c.top), cancelBottom: Math.round(c.bottom), startTop: Math.round(s.top), startBottom: Math.round(s.bottom), cancelHeight: Math.round(c.height) }
    })
    // Classified difference (ii) as an assertion, so a layout change is deliberate. Baseline: Cancel sits BELOW Start and pushes it up by
    // its own height + gap. Feature: Cancel sits in a row ABOVE Start and Start does not move (a quick second tap on Start never lands on Cancel).
    const l = notes.cancelVsStart
    notes.layout = { idleStartTop: idleTop, ...l }
    if (CONFIG.baseline) expect(l.cancelTop >= l.startBottom && l.startTop < idleTop && idleTop - l.startTop >= l.cancelHeight, `baseline layout ${JSON.stringify(notes.layout)}`)
    else expect(l.cancelBottom <= l.startTop && Math.abs(l.startTop - idleTop) <= 1, `feature layout ${JSON.stringify(notes.layout)}`)
    mock.holdUpload = false; releaseUpload()
    await p.getByRole('heading', { name: 'Đang xử lý' }).waitFor({ timeout: 20_000 })
  })
  // The poll cadence continues after the first poll (the exact first-window count is asserted in 2.*).
  await check('2.polling-continues-with-same-request', async () => {
    await openReview()
    await legacyInput().setInputFiles(pdf)
    await tick()
    await start().click()
    await p.getByRole('heading', { name: 'Đang xử lý' }).waitFor({ timeout: 20_000 })
    const t0 = Date.now()
    while (calls.log.filter((x) => x === 'GET /api/v1/reviews/:rid').length < 2 && Date.now() - t0 < 8000) await p.waitForTimeout(200)
    const polls = calls.log.filter((x) => x.startsWith('GET'))
    expect(polls.length >= 2 && polls.every((x) => x === 'GET /api/v1/reviews/:rid'), `polls ${JSON.stringify(calls.log)}`)
    expect(calls.upload === 1 && calls.create === 1, `uploads ${calls.upload}, creates ${calls.create} while polling`)
  })
  await check('7.cancel-appears-takes-focus-and-cancels', async () => {
    await openReview()
    mock.holdUpload = true
    await legacyInput().setInputFiles(pdf)
    await tick()
    await start().click()
    const cancel = p.getByRole('button', { name: 'Hủy tải lên' })
    await cancel.waitFor()
    expect(await p.getByRole('status').filter({ hasText: 'Đang tải hợp đồng lên' }).count() === 1, 'upload step not announced')
    expect(await cancel.evaluate((el) => el === document.activeElement), 'focus not on cancel')
    expect(await cancel.evaluate((el) => el.getBoundingClientRect().height >= 44), 'cancel under 44 px')
    await p.waitForTimeout(650) // past the feature's 600 ms ignore window (a no-op wait on the baseline)
    await cancel.click()
    await p.getByRole('status').filter({ hasText: 'Đã dừng tải lên' }).waitFor({ timeout: 5000 })
    mock.holdUpload = false; releaseUpload()
    await p.waitForTimeout(300)
    expect(calls.create === 0, `a review was created after cancelling (${calls.create})`)
    expect(await card().count() === 1 && !(await start().isDisabled()), 'file lost or start disabled after cancel')
  })
  // Classified difference (ii): the feature ignores a tap on Cancel within 600 ms of it appearing; the baseline cancels at once.
  await check('7.early-tap-on-cancel', async () => {
    await openReview()
    mock.holdUpload = true
    await legacyInput().setInputFiles(pdf)
    await tick()
    await start().click()
    await p.getByRole('button', { name: 'Hủy tải lên' }).waitFor()
    await p.evaluate(() => document.querySelector('.contract-review__cancel').click()) // in-page: well inside 600 ms
    await p.waitForTimeout(150)
    const cancelled = await p.getByText('Đã dừng tải lên').count() === 1
    notes.earlyTapCancelsUpload = cancelled
    expect(cancelled === CONFIG.baseline, `early tap cancelled=${cancelled} (expected ${CONFIG.baseline ? 'cancelled on the baseline' : 'ignored on the feature'})`)
    mock.holdUpload = false; releaseUpload()
    await p.waitForTimeout(200)
  })
  await check('7.label-has-input-file-at-least-44px', async () => {
    await openReview()
    const sizes = await p.evaluate(() => [...document.querySelectorAll('main label:has(input[type=file])')].filter((el) => el.getBoundingClientRect().width > 0)
      .map((el) => ({ cls: el.className, w: Math.round(el.getBoundingClientRect().width), h: Math.round(el.getBoundingClientRect().height) })))
    notes.fileLabelSizes = sizes
    expect(sizes.length >= 1, 'no visible label:has(input[type=file])')
    expect(sizes.every((s) => s.w >= 44 && s.h >= 44), `labels under 44 px: ${JSON.stringify(sizes)}`)
    const legacy = sizes.find((s) => s.cls.includes('contract-review__pick-file'))
    expect(legacy && legacy.h >= 44, 'legacy "Chọn tệp" label missing or under 44 px high')
  })

  // ---------- detector sanity + no stray errors ----------
  if (CONFIG.baseline) na('detector.pdf-lib-requested-for-a-multi-page-pdf', 'baseline has no multi-page input')
  else await check('detector.pdf-lib-requested-for-a-multi-page-pdf', async () => {
    await openReview()
    await p.locator('.page-list__pick input[type=file]').setInputFiles([sources.jpg, sources.png])
    await p.waitForFunction(() => { const rows = [...document.querySelectorAll('.page-list__row')]; return rows.length === 2 && rows.every((r) => r.querySelector('img.page-list__thumb')?.complete && r.querySelector('img.page-list__thumb').naturalWidth > 0) }, null, { timeout: 60_000 })
    await ack().check()
    requests.length = 0
    await start().click()
    await p.getByRole('heading', { name: 'Đang xử lý' }).waitFor({ timeout: 20_000 }).catch(async () => { throw new Error(`no review screen; alerts: ${await alerts()}; status: ${await p.locator('.contract-review__bottom [role=status]').textContent()}; requests: ${requests.filter((u) => /pdf|lib|chunk/i.test(u)).join(',')}; console: ${consoleErrors.join(' / ')}`) })
    expect(requests.some((url) => /pdf-lib/i.test(url)), 'a 2-page build did not request a pdf-lib chunk: the pdf-lib detector would be blind')
  })
  await check('no-console-errors-and-no-unexpected-requests', async () => {
    expect(consoleErrors.length === 0, `console errors: ${consoleErrors.join(' / ')}`)
    expect(calls.unexpected.length === 0, `unexpected requests: ${calls.unexpected}`)
  })

  notes.unexpectedRequests = calls.unexpected
  await p.close()
  return JSON.stringify({ check: 'legacy-upload', ...summarize(), engine, version: browser?.version(), baseline: CONFIG.baseline, results, notes }, null, 1)
}
