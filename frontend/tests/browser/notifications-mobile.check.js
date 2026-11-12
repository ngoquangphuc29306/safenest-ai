// Browser regression check for Task 11 (notification center on a phone). Not part of `node --test`: it needs a browser.
// The notification center exists only in the development preview (synthetic, labelled fixtures; nothing is fetched).
// A real signed-in user gets an honest "not connected" notice instead (covered by landlord-mobile.check.js).
//   VITE_ENABLE_FRONTEND_PREVIEW=true npx vite --port 5179 --strictPort
//   playwright-cli open --browser=chrome && playwright-cli run-code --filename=tests/browser/notifications-mobile.check.js
async page => {
  const PREVIEW = globalThis.PREVIEW_URL || 'http://localhost:5179'
  const expect = (ok, message) => { if (!ok) throw new Error(`notifications-mobile: ${message}`) }
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  const measure = () => page.evaluate(() => {
    const main = document.querySelector('main')
    const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden' }
    const controls = [...main.querySelectorAll('button, a[href]')].filter(visible)
    const small = controls.map((el) => ({ el, r: el.getBoundingClientRect() })).filter(({ r }) => r.width < 44 || r.height < 44)
      .map(({ el, r }) => `${(el.getAttribute('aria-label') || el.textContent).trim().slice(0, 24)} ${Math.round(r.width)}x${Math.round(r.height)}`)
    const texts = [...main.querySelectorAll('*')].filter((el) => visible(el) && [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))
    const tiny = texts.filter((el) => parseFloat(getComputedStyle(el).fontSize) < 12).map((el) => `${el.textContent.trim().slice(0, 22)} ${getComputedStyle(el).fontSize}`)
    const glyphs = controls.filter((el) => /[›×✓]/.test(el.textContent)).map((el) => el.textContent.trim().slice(0, 20))
    return { overflow: document.documentElement.scrollWidth - innerWidth, width: main.getBoundingClientRect().width, small, tiny, glyphs }
  })
  const layoutOk = async (width, label) => {
    const m = await measure()
    expect(m.overflow <= 0, `${width}px ${label}: page scrolls sideways by ${m.overflow}px`)
    expect(m.width >= Math.min(width, 600) - 1, `${width}px ${label}: screen is ${m.width}px wide`)
    expect(m.small.length === 0, `${width}px ${label}: controls under 44px: ${m.small.join('; ')}`)
    expect(m.tiny.length === 0, `${width}px ${label}: text under 12px: ${m.tiny.join('; ')}`)
    expect(m.glyphs.length === 0, `${width}px ${label}: glyphs used as icons: ${m.glyphs.join('; ')}`)
  }
  const openCenter = async () => {
    await page.goto(`${PREVIEW}/landlord`)
    await page.evaluate(() => { localStorage.clear(); sessionStorage.clear() })
    await page.reload()
    await page.getByRole('button', { name: /trung tâm thông báo/i }).click()
    await page.getByRole('heading', { level: 1, name: 'Thông báo' }).waitFor()
  }
  const unreadBadge = () => page.locator('.notification-center__unread [aria-hidden="true"]').textContent()

  const results = []
  for (const width of [320, 360, 375, 390, 430]) {
    await page.setViewportSize({ width, height: 780 })
    await openCenter()
    await layoutOk(width, 'center')

    // 1. A real list; unread is said in words (not only a coloured dot); timestamps are machine-readable.
    const items = page.locator('.notification-center__list > ul > li')
    const count = await items.count()
    expect(count >= 2, `${width}px: notifications are not list items (${count})`)
    const first = items.first()
    expect(/Chưa đọc/.test(await first.textContent()), `${width}px: unread state is not stated in text`)
    expect(await first.locator('time[datetime]').count() === 1, `${width}px: timestamp is not a <time datetime>`)
    expect(/thông báo chưa đọc/.test(await page.locator('.notification-center__header').textContent()), `${width}px: unread count has no words`)

    // 2. Marking one read: the count drops, the item says so, and keyboard focus stays on the item (its button is gone).
    const before = Number(await unreadBadge())
    await first.getByRole('button', { name: /Đánh dấu đã đọc/ }).click()
    expect(Number(await unreadBadge()) === before - 1, `${width}px: unread count did not drop`)
    expect(!/Chưa đọc/.test(await first.textContent()), `${width}px: item still says unread`)
    const active = await page.evaluate(() => ({ tag: document.activeElement?.tagName, inList: Boolean(document.activeElement?.closest('.notification-center__list')) }))
    expect(active.tag !== 'BODY' && active.inList, `${width}px: focus lost after marking read ${JSON.stringify(active)}`)

    // 3. Mark all read: the button disables itself, so focus must not fall to <body>.
    await page.getByRole('button', { name: /Đánh dấu tất cả đã đọc/ }).click()
    const afterAll = await page.waitForFunction(() => document.activeElement && document.activeElement !== document.body, null, { timeout: 2000 }).then(() => true, () => false)
    expect(afterAll, `${width}px: focus lost after "Đánh dấu tất cả đã đọc" (${await page.evaluate(() => document.activeElement?.tagName)})`)

    // 3b. Filters: an emptied filter shows a titled empty state that is ANNOUNCED once, by one live region: the always-present
    //     status carries the text, the empty-state box itself is not a second live region.
    await page.getByRole('button', { name: /^Chưa đọc/ }).click()
    await page.getByRole('status').filter({ hasText: 'Bạn đã đọc hết thông báo' }).first().waitFor()
    const liveRegions = await page.locator('.notification-center__list [role=status]').evaluateAll((els) => els.filter((el) => el.textContent.includes('Bạn đã đọc hết thông báo')).length)
    expect(liveRegions === 1, `${width}px: empty state announced by ${liveRegions} live regions (expected exactly 1)`)
    const statusAlwaysMounted = await page.locator('.notification-center__list > p[role=status]').count()
    expect(statusAlwaysMounted === 1, `${width}px: the list status region is not the single always-present one`)
    await layoutOk(width, 'empty filter')
    await page.getByRole('button', { name: /^Đã đọc/ }).click()
    expect(await items.count() === count, `${width}px: read filter does not list every read item`)

    // 4. Open a destination, then come back.
    await page.getByRole('button', { name: /^Tất cả/ }).click()
    await items.first().getByRole('button', { name: /Mở nội dung/ }).click()
    await page.waitForFunction(() => !document.querySelector('.notification-center'))
    results.push({ width, items: count })
  }

  // 5. 200% zoom: nothing scrolls sideways.
  for (const width of [160, 195, 215]) {
    await page.setViewportSize({ width, height: 420 })
    await openCenter()
    const m = await measure()
    expect(m.overflow <= 0, `${width}px: sideways ${m.overflow}px`)
    results.push({ width, zoom: '200%' })
  }
  return results
}
