// Browser regression check for Task 7 (AI report and saved contracts on a phone). Not part of `node --test`: it needs a browser.
// Signed-in production screens with EVERY request mocked in the browser (synthetic Supabase session, synthetic API answers built
// from the dev fixtures); nothing reaches Supabase or the backend. Same dev server as contract-review-flow.check.js:
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome && playwright-cli run-code --filename=tests/browser/report-mobile.check.js
// Task 7A's own check (report-clarity.check.js, dev preview) must stay green as well.
async page => {
  const APP = globalThis.REPORT_MOBILE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`report-mobile: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'tenant@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const CID = '11111111-1111-4111-8111-111111111111', CID2 = '33333333-3333-4333-8333-333333333333', CID3 = '44444444-4444-4444-8444-444444444444', RID = '22222222-2222-4222-8222-222222222222'
  const RAW_CODE = /\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/
  const mock = { review: null, contracts: 'list', listReview: null }
  const calls = { contracts: 0 }
  const json = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})

  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) }))
  await page.context().route(`${API}/**`, async (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (path === '/api/v1/me') return json(route, 200, { user_id: user.id, full_name: 'Người thuê mẫu', phone: null, phone_sharing_consent_at: null, roles: ['tenant'] })
    if (path.startsWith('/api/v1/reviews/')) return json(route, 200, mock.review)
    if (path === '/api/v1/contracts') {
      calls.contracts += 1
      if (mock.contracts === 'slow') await new Promise((resolve) => setTimeout(resolve, 2500))
      if (mock.contracts === 'error') return json(route, 503, { error: { code: 'SERVICE_UNAVAILABLE', message: 'x' } })
      if (mock.contracts === 'empty') return json(route, 200, { items: [], has_more: false })
      return json(route, 200, { has_more: false, items: [
        { contract_id: CID, original_filename: 'Hợp đồng thuê phòng trọ số 12 đường Nguyễn Văn Cừ quận 5 bản scan có chữ ký hai bên.pdf', size_bytes: 1834000, created_at: '2026-11-10T08:30:00Z' },
        { contract_id: CID2, original_filename: 'hop-dong-ky-tuc-xa.jpg', size_bytes: 412000, created_at: '2026-11-09T14:05:00Z' },
        // A timestamp the app cannot read: the card must show no date rather than an empty or bogus <time>.
        { contract_id: CID3, original_filename: 'hop-dong-ngay-loi.pdf', size_bytes: 1000, created_at: 'not-a-date' },
      ] })
    }
    if (path === `/api/v1/contracts/${CID3}/reviews`) return json(route, 200, { items: [], has_more: false })
    if (path === `/api/v1/contracts/${CID}/reviews`) return json(route, 200, { items: [mock.listReview], has_more: false })
    if (path === `/api/v1/contracts/${CID2}/reviews`) return json(route, 200, { items: [], has_more: false })
    return json(route, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
  })
  await page.goto(`${APP}/`)
  await page.evaluate((value) => localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)), session)
  const fixtures = await page.evaluate(async () => {
    const module = await import('/src/features/contract-review/devPreviewData.ts')
    return Object.fromEntries(module.devScenarios.map((scenario) => [scenario.id, scenario.review]))
  })
  const dto = (id) => ({ ...structuredClone(fixtures[id]), review_id: RID, contract_id: CID })
  // Partial evidence: the first finding has no verbatim quote; the second has a very long one.
  const partial = dto('v11-needs-attention')
  partial.report.findings[0].contract_quote = { text: null, page: null, quote_status: 'unavailable' }
  partial.report.findings[1].contract_quote.text = `${partial.report.findings[1].contract_quote.text} `.repeat(8).trim()

  const openReport = async (review) => {
    mock.review = review
    await page.goto(`${APP}/ai-review?review=${RID}`)
    await page.getByRole('button', { name: 'Xem báo cáo' }).click()
    await page.getByRole('heading', { level: 1, name: 'Báo cáo chi tiết' }).waitFor()
  }
  const measure = () => page.evaluate(() => {
    const main = document.querySelector('main')
    const scroller = main.querySelector('.review-flow-scroll, .saved-contracts__list')
    const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !el.closest('details:not([open]) > :not(summary)') }
    const controls = [...main.querySelectorAll('button, summary')].filter(visible)
    const small = controls.map((el) => ({ el, r: el.getBoundingClientRect() })).filter(({ r }) => r.width < 44 || r.height < 44)
      .map(({ el, r }) => `${(el.getAttribute('aria-label') || el.textContent).trim().slice(0, 30)} ${Math.round(r.width)}x${Math.round(r.height)}`)
    const texts = [...main.querySelectorAll('*')].filter((el) => visible(el) && [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))
    const tiny = texts.filter((el) => parseFloat(getComputedStyle(el).fontSize) < 12).map((el) => `${el.textContent.trim().slice(0, 25)} ${getComputedStyle(el).fontSize}`)
    return {
      overflow: document.documentElement.scrollWidth - innerWidth,
      scrollerOverflow: scroller ? scroller.scrollWidth - scroller.clientWidth : 0,
      mainWidth: main.getBoundingClientRect().width,
      small, tiny,
      // The shared bottom navigation (Batch 1) is out of scope here.
      disabled: [...main.querySelectorAll('button:disabled')].filter((el) => visible(el) && !el.closest('.safe-room__navigation')).map((el) => el.textContent.trim()),
    }
  })
  const fontSize = (selector) => page.locator(selector).first().evaluate((el) => parseFloat(getComputedStyle(el).fontSize))

  const results = []
  for (const width of [320, 360, 375, 390, 430]) {
    await page.setViewportSize({ width, height: 780 })

    // 1. Populated report: phone-wide, readable, no dead controls, nothing sideways.
    await openReport(dto('v11-needs-attention'))
    let m = await measure()
    expect(m.overflow <= 0 && m.scrollerOverflow <= 0, `${width}px: sideways scroll ${m.overflow}/${m.scrollerOverflow}`)
    expect(m.mainWidth >= width - 1, `${width}px: report is ${m.mainWidth}px wide`)
    expect(m.small.length === 0, `${width}px: controls under 44px: ${m.small.join('; ')}`)
    expect(m.tiny.length === 0, `${width}px: text under 12px: ${m.tiny.join('; ')}`)
    expect(m.disabled.length === 0, `${width}px: disabled controls that do nothing: ${m.disabled.join('; ')}`)
    for (const selector of ['.report-summary p', '.report-explanation p', '.report-quote blockquote'])
      expect(await fontSize(selector) >= 16, `${width}px: ${selector} under 16px`)

    // 2. Hierarchy: summary, then the findings, then the clause list; the legal disclaimer is visible at the end.
    const order = await page.evaluate(() => ['report-summary-title', 'report-findings-title', 'report-coverage-title']
      .map((id) => document.getElementById(id)?.getBoundingClientRect().top ?? NaN))
    expect(order.every((top, i) => !Number.isNaN(top) && (i === 0 || top > order[i - 1])), `${width}px: section order ${order}`)
    const disclaimer = page.locator('.report-disclaimer')
    expect(await disclaimer.isVisible() && /tư vấn pháp lý/.test(await disclaimer.textContent()), `${width}px: legal disclaimer not visible`)
    const text = await page.locator('.review-flow-scroll').textContent()
    expect(!RAW_CODE.test(text), `${width}px: raw diagnostic code ${text.match(RAW_CODE)?.[0]}`)

    // 3. Findings index: one entry per finding, each moves focus to its finding just below the header.
    const findings = await page.locator('article.report-finding').count()
    const index = page.getByRole('navigation', { name: 'Các điểm cần chú ý' }).getByRole('button')
    expect(findings >= 2 && await index.count() === findings, `${width}px: index has ${await index.count()} entries for ${findings} findings`)
    await index.last().click()
    const landed = await page.evaluate(() => {
      const active = document.activeElement
      const top = active.getBoundingClientRect().top - document.querySelector('.review-flow-scroll').getBoundingClientRect().top
      return { finding: active.matches('article.report-finding'), last: active === [...document.querySelectorAll('article.report-finding')].at(-1), top }
    })
    expect(landed.finding && landed.last && landed.top >= 0 && landed.top < 80, `${width}px: index jump landed ${JSON.stringify(landed)}`)
    for (const label of ['Trích đoạn hợp đồng', 'Giải thích của AI', 'Câu hỏi nên làm rõ'])
      expect(await page.locator('article.report-finding').first().getByText(label).count() >= 1, `${width}px: finding lacks "${label}"`)

    // 4. Partial and long evidence: a missing quote is said plainly, a long quote wraps inside the card.
    await openReport(partial)
    expect(await page.getByText('Không có trích đoạn nguyên văn cho điểm này.').count() === 1, `${width}px: missing quote not stated`)
    m = await measure()
    expect(m.overflow <= 0 && m.scrollerOverflow <= 0, `${width}px: long quote overflows ${m.overflow}/${m.scrollerOverflow}`)

    // 5. Incomplete and OCR-uncertain reports keep their caveats; reference passages stay reference-only.
    await openReport(dto('v11-ocr-uncertain'))
    expect(/OCR/.test(await page.locator('.review-flow-scroll').textContent()), `${width}px: OCR caveat missing`)
    // Reference passages (schema 1.1): the section title is exactly "Tài liệu tham khảo"; no badge, no "chưa xác minh tính áp dụng" text anywhere;
    // the one neutral note stays. A finding without legal_references shows no "Văn bản pháp luật được dẫn kèm" section, not even an empty state.
    await openReport(dto('v11-reference-passages'))
    const refs = await page.locator('.review-flow-scroll').textContent()
    expect(refs.includes('Chưa phải căn cứ pháp lý'), `${width}px: reference note missing`)
    expect(await page.getByRole('heading', { level: 4, name: 'Tài liệu tham khảo', exact: true }).count() >= 1, `${width}px: passages title is not exactly "Tài liệu tham khảo"`)
    expect(!/xác minh tính áp dụng/i.test(refs), `${width}px: the "chưa xác minh tính áp dụng" wording is still shown`)
    expect(!refs.includes('Văn bản pháp luật được dẫn kèm') && !refs.includes('Không có văn bản pháp luật nào được dẫn kèm') && await page.locator('.report-legal-basis').count() === 0, `${width}px: empty legal-reference section is shown`)
    expect(!refs.includes('Giới hạn của điểm này') && !refs.includes('Giới hạn của báo cáo'), `${width}px: a removed limitation section is back`)
    const split = await page.evaluate(() => { const all = [...document.querySelectorAll('article.report-finding')]; return { all: all.length, withPassages: all.filter((a) => a.querySelector('.report-references')).length, source: all.filter((a) => a.querySelector('.report-reference__source a')).length } })
    expect(split.all >= 2 && split.withPassages >= 1 && split.withPassages < split.all && split.source >= 1, `${width}px: findings with/without passages ${JSON.stringify(split)}`)
    m = await measure()
    expect(m.overflow <= 0 && m.scrollerOverflow <= 0 && m.tiny.length === 0, `${width}px: references ${m.overflow}/${m.scrollerOverflow} ${m.tiny.join('; ')}`)
    // Legal references supplied: the heading and the list render as before; findings without any still show nothing.
    await openReport(dto('v11-legal-reference-supplied'))
    const legal = await page.locator('.report-legal-basis').first().textContent()
    expect(legal.includes('Văn bản pháp luật được dẫn kèm') && legal.includes('chưa được xác minh trong ứng dụng này'), `${width}px: legal reference heading/caveat missing`)
    expect(await page.locator('.report-legal-basis').count() === 1 && !(await page.locator('.review-flow-scroll').textContent()).includes('Không có văn bản pháp luật nào được dẫn kèm'), `${width}px: legal section count or empty state`)
    expect(await page.locator('.report-quote .report-chip').first().textContent() !== '', `${width}px: quote status chip missing`)
    // Both on one finding: the legal-reference section and the reference passages are separate, each with its own heading.
    const both = dto('v11-reference-passages')
    both.report.findings[0].legal_references = dto('v11-legal-reference-supplied').report.findings[0].legal_references
    await openReport(both)
    const bothText = await page.locator('.review-flow-scroll').textContent()
    expect(bothText.includes('Văn bản pháp luật được dẫn kèm') && await page.getByRole('heading', { level: 4, name: 'Tài liệu tham khảo', exact: true }).count() >= 1, `${width}px: legal references + passages together`)
    // Schema 1.0 report: no passages, no legal-reference section, no empty state, still renders.
    const legacy = dto('v10-completed')
    legacy.report.input_quality = 'acceptable' // the dev fixture says degraded, which the client rejects for a `completed` review
    await openReport(legacy)
    const v10 = await page.locator('.review-flow-scroll').textContent()
    expect(await page.locator('.report-references').count() === 0 && !v10.includes('Văn bản pháp luật được dẫn kèm') && !v10.includes('Không có văn bản pháp luật nào được dẫn kèm') && !v10.includes('Giới hạn của'), `${width}px: v1.0 report`)
    await openReport(dto('v11-no-risk-selected'))
    expect(/không có nghĩa là hợp đồng an toàn/.test(await page.locator('.review-flow-scroll').textContent()), `${width}px: no-findings caveat missing`)

    // 6. Saved contracts: populated, then loading, error with retry, empty with an action.
    mock.contracts = 'list'; mock.listReview = dto('v11-needs-attention')
    await page.goto(`${APP}/contracts`)
    await page.locator('.saved-contract-card').nth(1).waitFor()
    m = await measure()
    expect(m.overflow <= 0 && m.small.length === 0 && m.tiny.length === 0 && m.disabled.length === 0,
      `${width}px: contracts ${m.overflow} | ${m.small.join('; ')} | ${m.tiny.join('; ')} | disabled: ${m.disabled.join('; ')}`)
    expect(m.mainWidth >= width - 1, `${width}px: contracts screen is ${m.mainWidth}px wide`)
    const cards = page.locator('.saved-contract-card')
    expect(await cards.nth(0).getByRole('button', { name: /Xem kết quả/ }).count() === 1, `${width}px: reviewed contract has no open action`)
    expect(await cards.nth(1).getByRole('button').count() === 0 && /Chưa có lần rà soát/.test(await cards.nth(1).textContent()), `${width}px: unreviewed contract offers a dead action`)
    expect(await cards.nth(0).locator('time').evaluate((t) => !Number.isNaN(Date.parse(t.getAttribute('datetime'))) && t.textContent.trim() !== ''),
      `${width}px: timestamp is not a readable <time datetime>`)
    const badDate = await cards.nth(2).evaluate((card) => ({
      times: [...card.querySelectorAll('time')].map((t) => `${t.getAttribute('datetime')}|${t.textContent}`),
      meta: card.querySelector('.saved-contract-card__file-copy p').textContent.trim(),
    }))
    expect(badDate.times.length === 0 && !badDate.meta.startsWith('·'), `${width}px: unreadable date rendered as ${JSON.stringify(badDate)}`)
    expect(await cards.nth(0).locator('h2').evaluate((el) => el.scrollHeight <= el.clientHeight + 1 && getComputedStyle(el).webkitLineClamp === 'none'),
      `${width}px: contract file name is cut`)
    await cards.nth(0).getByRole('button', { name: /Xem kết quả/ }).click()
    await page.waitForURL(/\/ai-review\?review=/)

    mock.contracts = 'slow'
    await page.goto(`${APP}/contracts`)
    const loading = await page.getByRole('status').filter({ hasText: 'Đang tải danh sách' }).waitFor({ timeout: 2000 }).then(() => true, () => false)
    expect(loading, `${width}px: loading not announced`)
    mock.contracts = 'error'
    await page.goto(`${APP}/contracts`)
    await page.getByRole('alert').waitFor()
    const before = calls.contracts
    mock.contracts = 'empty'
    await page.getByRole('button', { name: 'Thử lại' }).click()
    await page.getByRole('status').filter({ hasText: 'Chưa có hợp đồng' }).waitFor()
    expect(calls.contracts > before, `${width}px: retry did not reload`)
    await page.getByRole('button', { name: 'Tải hợp đồng lên' }).click()
    await page.waitForURL(/\/ai-review/)
    results.push({ width, findings })
  }

  // 7. 200% zoom (160-215 CSS px): neither the page nor the report scroller scrolls sideways.
  for (const width of [160, 195, 215]) {
    await page.setViewportSize({ width, height: 400 })
    await openReport(partial)
    const m = await measure()
    expect(m.overflow <= 0 && m.scrollerOverflow <= 0, `${width}px: sideways scroll ${m.overflow}/${m.scrollerOverflow}`)
    results.push({ width, zoom: '200%' })
  }
  return results
}
