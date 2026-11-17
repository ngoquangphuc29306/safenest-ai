// Browser regression check for Task 7A (report clarity and coverage navigation). Not part of `node --test`: it needs a browser.
// Run against the dev preview (synthetic fixtures only), with the globally installed Playwright CLI (no project dependency):
//   VITE_ENABLE_FRONTEND_PREVIEW=true npx vite --port 5179 --strictPort
//   playwright-cli open --browser=chrome && playwright-cli run-code --filename=tests/browser/report-clarity.check.js
// Set globalThis.REPORT_URL to use another origin. Throws on the first failed expectation; returns a summary per width.
async page => {
  const url = globalThis.REPORT_URL || 'http://localhost:5179/ai-review'
  const RAW_CODE = /\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/
  const expect = (ok, message) => { if (!ok) throw new Error(`report-clarity: ${message}`) }
  const results = []
  for (const width of [320, 390, 430]) {
    await page.setViewportSize({ width, height: 844 })
    await page.goto(url)
    await page.getByRole('button', { name: 'Báo cáo', exact: true }).click()
    const scroller = page.locator('.review-report-scroll')
    await scroller.waitFor()

    // 1. No internal diagnostic code anywhere in the report (collapsed rows included), caveats still there.
    const text = await scroller.evaluate((el) => el.textContent)
    expect(!RAW_CODE.test(text), `${width}px: raw diagnostic code rendered: ${text.match(RAW_CODE)?.[0]}`)
    for (const caveat of ['chưa được sàng lọc đầy đủ', 'xác minh pháp lý', 'OCR', 'Chưa sàng lọc đầy đủ'])
      expect(text.includes(caveat), `${width}px: caveat missing: ${caveat}`)
    // The canonical report has no legal_references: no section and no empty state for them; no reference badge wording; no removed limitation sections.
    for (const gone of ['Không có văn bản pháp luật nào được dẫn kèm', 'Văn bản pháp luật được dẫn kèm', 'Chưa xác minh tính áp dụng', 'Giới hạn của điểm này', 'Giới hạn của báo cáo'])
      expect(!text.includes(gone), `${width}px: "${gone}" is shown`)

    // 2. Coverage ledger: renamed, one collapsed row per extracted clause.
    await expect((await page.locator('#report-coverage-title').textContent()) === 'Tình trạng kiểm tra các điều khoản', `${width}px: coverage title`)
    const rows = page.locator('details.report-coverage__details')
    const rowCount = await rows.count()
    const clauses = await page.locator('.report-coverage__summary').first().evaluate((dl) =>
      [...dl.querySelectorAll('dd')].reduce((sum, dd) => sum + Number(dd.textContent), 0))
    expect(rowCount > 0 && rowCount === clauses, `${width}px: ${rowCount} rows for ${clauses} clauses`)
    expect((await rows.evaluateAll((all) => all.filter((d) => d.open).length)) === 0, `${width}px: rows must start collapsed`)

    // 3. Keyboard accordion.
    const firstSummary = rows.first().locator('summary')
    await firstSummary.focus()
    await page.keyboard.press('Enter')
    expect(await rows.first().evaluate((d) => d.open), `${width}px: Enter must open a row`)
    await page.keyboard.press('Enter')
    expect(!(await rows.first().evaluate((d) => d.open)), `${width}px: Enter must close a row`)

    // 4. "Xem phân tích Điều N" lands on the same clause's finding, focused and visible under the header.
    const linked = rows.filter({ has: page.locator('.report-coverage__link') }).first()
    await linked.locator('summary').click()
    const link = linked.locator('.report-coverage__link')
    const label = await link.textContent()
    expect(/^Xem phân tích (Điều \d+|điều khoản này)$/.test(label), `${width}px: link label "${label}"`)
    await link.click()
    const landed = await page.evaluate(() => {
      const active = document.activeElement
      const box = document.querySelector('.review-report-scroll').getBoundingClientRect()
      const rect = active.getBoundingClientRect()
      return { cls: active.className, top: rect.top - box.top, title: active.querySelector('.report-finding__title')?.textContent }
    })
    expect(landed.cls.includes('report-finding'), `${width}px: focus did not move to the finding (${landed.cls})`)
    expect(landed.top >= 0 && landed.top < 80, `${width}px: finding top at ${landed.top}px, not just below the header`)

    // 5. The way back opens the same clause row and focuses it.
    const clause = label.replace('Xem phân tích ', '')
    await page.locator(':focus .report-finding__coverage-link').click()
    const back = await page.evaluate(() => ({ tag: document.activeElement.tagName, open: document.activeElement.parentElement.open,
      clause: document.activeElement.querySelector('.report-coverage__clause')?.textContent }))
    expect(back.tag === 'SUMMARY' && back.open && (clause === 'điều khoản này' || back.clause === clause), `${width}px: return path ${JSON.stringify(back)}`)

    // 6. No horizontal overflow with every row open.
    await rows.evaluateAll((all) => all.forEach((d) => { d.open = true }))
    const overflow = await page.evaluate(() => ({
      doc: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      scroller: (() => { const el = document.querySelector('.review-report-scroll'); return el.scrollWidth - el.clientWidth })(),
    }))
    expect(overflow.doc <= 0 && overflow.scroller <= 0, `${width}px: horizontal overflow ${JSON.stringify(overflow)}`)
    results.push({ width, rows: rowCount, link: label, landedTop: Math.round(landed.top), overflow })
  }
  // 7. 200% browser zoom on a 320/390/430 px phone = a 160/195/215 px CSS viewport: no control added by Task 7A sticks out of its own card,
  //    and the page itself never scrolls sideways. (The finding card header is 4 px too wide at 160 px on dev already: reported, not asserted.)
  for (const width of [160, 195, 215]) {
    await page.setViewportSize({ width, height: 844 })
    await page.goto(url)
    await page.getByRole('button', { name: 'Báo cáo', exact: true }).click()
    await page.locator('.review-report-scroll').waitFor()
    const zoom = await page.evaluate(() => {
      document.querySelectorAll('details').forEach((d) => { d.open = true })
      const scroller = document.querySelector('.review-report-scroll')
      const box = scroller.getBoundingClientRect()
      const owned = 'summary.report-coverage__item-head, .report-coverage__chips .report-chip, .report-coverage__link, .report-finding__coverage-link'
      const clipped = [...scroller.querySelectorAll(owned)].filter((el) => {
        const card = el.closest('.report-coverage__item, .report-finding').getBoundingClientRect()
        const b = el.getBoundingClientRect()
        return b.width > 0 && (b.right > card.right + 0.5 || b.left < card.left - 0.5)
      }).map((el) => el.className)
      const ledger = document.querySelector('.report-coverage')
      return { doc: document.documentElement.scrollWidth - document.documentElement.clientWidth, ledger: ledger.scrollWidth - ledger.clientWidth,
        reportScroller: scroller.scrollWidth - scroller.clientWidth, clipped, box: Math.round(box.width) }
    })
    expect(zoom.doc <= 0 && zoom.ledger <= 0 && zoom.clipped.length === 0, `${width}px (200% zoom): ${JSON.stringify(zoom)}`)
    results.push({ width, zoom: '200%', ...zoom })
  }
  return results
}
