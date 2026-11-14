// Desktop harness smoke for the physical-device QA kit (Task 22). NOT device evidence: it only proves the kit works
// (HTTPS origin, proxy, mock auth/API, fault modes) in desktop Chromium/WebKit before the owner uses real phones.
// Drives the REAL app and the REAL mock backend (no in-browser mocks): kit started with `node tests/qa/start-qa.mjs --ip <ip>`.
//   playwright-cli open --browser=chrome --config=tests/qa/playwright-cli.qa.json   (ignoreHTTPSErrors for the self-signed cert)
//   playwright-cli run-code --filename=tests/qa/desktop-smoke.check.js
// Edit CONFIG below (run-code scripts see no env/globals). Returns { engine, results, notes }; throws nothing.
async page => {
  const CONFIG = {
    app: 'https://192.168.1.215:5443', // the origin start-qa.mjs printed (the bundle's API/Auth origin must match it)
    mock: 'http://127.0.0.1:8788', // QA controls, PC only (page.request runs in the Playwright process, not in the page)
    fixtureDir: 'E:/project/safenest-ai-mobile-iphone/frontend/tests/fixtures/pages/',
    faults: ['upload-503-once', 'review-create-500-once', 'drop-connection-once'], // add 'upload-timeout-once' (~3 min)
  }
  const APP = CONFIG.app
  const NOTE = 'Chưa xác nhận được kết quả tải lên'
  const TERMINAL = 'Báo cáo cần bạn xem kỹ' // needs_attention + DOCUMENT_UNREADABLE from the mock
  const browser = page.context().browser()
  const engine = `${browser?.browserType().name()} ${browser?.version()}`
  const results = {}, notes = {}
  const expect = (ok, message) => { if (!ok) throw new Error(message) }
  const check = async (name, fn) => {
    try { await fn(); results[name] = 'PASS' } catch (error) { results[name] = `FAIL: ${String(error?.message ?? error).slice(0, 400)}` }
  }
  const qa = async (path, method = 'GET') => (await (method === 'POST' ? page.request.post(`${CONFIG.mock}${path}`) : page.request.get(`${CONFIG.mock}${path}`))).json()
  const log = async () => (await qa('/__qa/log')).entries
  const uploads = (entries) => entries.filter((e) => e.path === '/api/v1/contracts' && e.method === 'POST')
  const creates = (entries) => entries.filter((e) => /\/reviews$/.test(e.path) && e.method === 'POST')
  const start = () => page.locator('.contract-review__start')
  const rows = () => page.locator('.page-list__row')
  const ack = () => page.locator('.data-notice input[type=checkbox]')
  // The error alert plus the ambiguity note, which is a separate paragraph (.contract-review__notice), not part of the alert.
  const alerts = async () => [...await page.locator('[role=alert]').allTextContents(), ...await page.locator('.contract-review__notice').allTextContents()].join(' | ')

  const openReview = async () => {
    await page.goto(`${APP}/ai-review`)
    await page.locator('.page-list').waitFor()
  }
  const addTwoPages = async () => {
    await page.locator('.page-list__pick input[type=file]').setInputFiles([`${CONFIG.fixtureDir}orientation-1.jpg`, `${CONFIG.fixtureDir}orientation-6.jpg`])
    await page.waitForFunction(() => document.querySelectorAll('.page-list__row').length === 2)
    expect(await start().isDisabled(), 'Start enabled before the acknowledgement')
    await ack().check()
    expect(!(await start().isDisabled()), 'Start disabled after the acknowledgement')
  }
  const finishAndBack = async () => {
    await page.getByRole('heading', { name: TERMINAL }).waitFor({ timeout: 45_000 })
    await page.getByRole('button', { name: 'Quay lại', exact: true }).click()
    await page.locator('.page-list').waitFor()
    expect(await rows().count() === 0 && !(await ack().isChecked()), 'Back after the terminal review did not clear the pages and the acknowledgement')
  }

  await check('A.qa-info secure context', async () => {
    await page.goto(`${APP}/tests/qa/qa-info.html`)
    const text = await page.locator('#text').inputValue()
    notes.qaInfo = text.split('\n').slice(0, 4).join('; ')
    expect(/isSecureContext: true/.test(text) && /typeof crypto.randomUUID: function/.test(text), text)
  })

  await check('B.sign in through the real Login screen (mock auth)', async () => {
    await qa('/__qa/reset', 'POST')
    await page.goto(`${APP}/`)
    await page.evaluate(() => localStorage.clear())
    await page.reload()
    await page.getByRole('button', { name: 'Đăng nhập' }).click()
    await page.locator('#login-username').fill('tester@example.invalid')
    await page.locator('#login-password').fill('any-password-mock')
    await page.locator('.login__submit').click()
    await page.locator('.login').waitFor({ state: 'detached', timeout: 15_000 })
    const entries = await log()
    expect(entries.some((e) => e.path === '/auth/v1/token' && e.grant === 'password' && e.status === 200), `no password grant: ${JSON.stringify(entries.map((e) => `${e.method} ${e.path} ${e.status}`))}`)
    expect(!JSON.stringify(entries).includes('any-password-mock'), 'password in the mock log')
  })

  await check('C.two pages -> one 2-page PDF upload -> terminal review -> Back clears', async () => {
    await openReview()
    await addTwoPages()
    await start().click()
    await finishAndBack()
    const entries = await log()
    const up = uploads(entries)
    expect(up.length === 1 && up[0].status === 201, `uploads ${JSON.stringify(up)}`)
    expect(up[0].upload.magic === 'pdf' && up[0].upload.pdfPages === 2, `upload ${JSON.stringify(up[0].upload)}`)
    expect(creates(entries).length === 1 && creates(entries)[0].status === 202, 'review not created exactly once')
    expect(entries.some((e) => e.reviewStatus === 'needs_attention'), 'terminal state never served')
    notes.firstUpload = up[0].upload
  })

  for (const mode of CONFIG.faults) {
    await check(`D.fault ${mode}`, async () => {
      const before = await log()
      const contractsBefore = (await qa('/__qa/uploads')).items.length
      await openReview()
      await addTwoPages()
      await qa(`/__qa/fault?mode=${mode}`, 'POST')
      await start().click()
      await page.getByRole('button', { name: 'Thử lại' }).waitFor({ timeout: 200_000 })
      const text = await alerts()
      const ambiguous = mode !== 'review-create-500-once'
      expect(text.includes(NOTE) === ambiguous, `ambiguity note ${ambiguous ? 'missing' : 'shown'}: ${text}`)
      notes[mode] = { alert: text.slice(0, 200) }
      await page.getByRole('button', { name: 'Thử lại' }).click()
      await finishAndBack()
      const entries = (await log()).slice(before.length)
      const up = uploads(entries), cr = creates(entries)
      const contracts = (await qa('/__qa/uploads')).items.length - contractsBefore
      notes[mode] = { ...notes[mode], uploads: up.map((e) => `${e.status} ${e.fault ?? ''} ${e.upload?.sha256?.slice(0, 12)}`), creates: cr.map((e) => `${e.status} ${e.fault ?? ''} ${e.idempotencyKey?.slice(0, 8)}`), contractsCreated: contracts }
      if (mode === 'review-create-500-once') {
        expect(up.length === 1 && cr.length === 2 && cr[0].status === 500 && cr[1].status === 202 && cr[0].idempotencyKey === cr[1].idempotencyKey, 'retry after a failed review request must not re-upload and must resend the same key')
        expect(contracts === 1, `${contracts} contracts`)
      } else {
        expect(up.length === 2 && up[0].upload?.sha256 === up[1].upload?.sha256, 'the retry did not send the same PDF bytes')
        expect(up[1].status === 201 && cr.length === 1 && cr[0].status === 202, 'retry did not upload once and create one review')
        // drop-connection stores the first upload, then loses the answer: a duplicate contract is the expected, documented outcome.
        expect(contracts === (mode === 'drop-connection-once' ? 2 : 1), `${contracts} contracts after ${mode}`)
      }
    })
  }
  await qa('/__qa/fault?mode=none', 'POST')
  return { engine, results, notes }
}
