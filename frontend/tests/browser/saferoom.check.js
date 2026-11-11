// Browser regression check for the production SafeRoom (Tasks 4–5). Not part of `node --test`: it needs a browser.
// The room API is mocked in the browser (synthetic rooms); nothing reaches a backend. Run against the dev preview:
//   VITE_ENABLE_FRONTEND_PREVIEW=true npx vite --port 5181 --strictPort
//   playwright-cli open --browser=chrome && playwright-cli run-code --filename=tests/browser/saferoom.check.js
// Set globalThis.SAFEROOM_URL to use another origin. Throws on the first failed expectation; returns a summary per width.
async page => {
  const url = globalThis.SAFEROOM_URL || 'http://localhost:5181/safe-room'
  const expect = (ok, message) => { if (!ok) throw new Error(`saferoom: ${message}`) }
  const room = (i) => ({ listing_id: `l-${i}`, title: `Phòng trọ mẫu số ${i} gần trường đại học, có ban công và chỗ để xe máy`, description: 'Mẫu tổng hợp',
    province: 'Thành phố Hồ Chí Minh', district: `Quận Bình Thạnh phường mẫu số ${i}`, rent_vnd: 3500000 + i * 250000, area_m2: '25.50', images: [] })
  let mode = 'rooms'
  const requests = []
  await page.unroute('**/api/v1/rooms**').catch(() => {})
  await page.route('**/api/v1/rooms**', async (route) => {
    requests.push(route.request().url())
    if (mode === 'slow') await new Promise((resolve) => setTimeout(resolve, 400))
    if (mode === 'error') return route.fulfill({ status: 503, contentType: 'application/json', body: '{"error":{"code":"unavailable","message":"x"}}' })
    if (mode === 'empty') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"items":[],"has_more":false}' })
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [1, 2, 3].map(room), has_more: false }) })
  })
  const open = async (next) => { mode = next; await page.goto(url); await page.waitForSelector('.safe-room__listing') }
  const results = []

  for (const width of [320, 360, 375, 390, 430]) {
    await page.setViewportSize({ width, height: 740 })

    // States: loading is announced, empty and error are distinct, retry fetches again.
    await open('slow')
    expect(await page.getByRole('status').filter({ hasText: 'Đang tải' }).count() === 1, `${width}px: loading state not announced`)
    await page.waitForSelector('.room-card')
    await open('empty')
    expect(await page.getByRole('status').filter({ hasText: 'Chưa có phòng' }).count() === 1, `${width}px: empty state`)
    await open('error')
    await page.getByRole('alert').waitFor()
    const retryContrast = await page.getByRole('button', { name: 'Thử lại' }).evaluate((el) => {
      const rgb = (value) => value.match(/\d+(\.\d+)?/g).slice(0, 3).map(Number)
      const lum = (c) => { const [r, g, b] = c.map((v) => v / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b }
      const [a, b] = [lum(rgb(getComputedStyle(el).color)), lum(rgb(getComputedStyle(el).backgroundColor))].sort((x, y) => y - x)
      return (a + 0.05) / (b + 0.05)
    })
    expect(retryContrast >= 4.5, `${width}px: "Thử lại" text contrast ${retryContrast.toFixed(2)} < 4.5`)
    const before = requests.length
    mode = 'rooms'
    await page.getByRole('button', { name: 'Thử lại' }).click()
    await page.waitForSelector('.room-card')
    expect(requests.length > before, `${width}px: retry did not request again`)

    // Layout: the screen fills the phone, nothing scrolls sideways, every control is at least 44 x 44.
    const layout = await page.evaluate(() => {
      const screen = document.querySelector('.safe-room').getBoundingClientRect()
      const small = [...document.querySelectorAll('.safe-room button:not([disabled]), .safe-room select, .safe-room__control')]
        .map((el) => [el, el.getBoundingClientRect()]).filter(([, r]) => r.width > 0 && (r.width < 44 || r.height < 44))
        .map(([el, r]) => `${el.className || el.tagName} ${Math.round(r.width)}x${Math.round(r.height)}`)
      const title = document.querySelector('.room-card__title')
      return { width: Math.round(screen.width), doc: document.documentElement.scrollWidth - document.documentElement.clientWidth, small,
        titleClipped: title.scrollWidth > title.clientWidth, titleEllipsis: getComputedStyle(title).textOverflow }
    })
    expect(layout.width === width, `${width}px: screen is ${layout.width}px wide, not fluid`)
    // Other screens share the `.safe-room` base class (account, contracts, landlord, notifications): they keep their own frame.
    const sharedBase = await page.evaluate(() => {
      const probe = Object.assign(document.createElement('main'), { className: 'safe-room' })
      document.body.append(probe)
      const probeWidth = Math.round(probe.getBoundingClientRect().width)
      probe.remove()
      return probeWidth
    })
    expect(sharedBase === Math.min(width, 390), `${width}px: plain .safe-room screens changed width (${sharedBase}px)`)
    expect(layout.doc <= 0, `${width}px: horizontal overflow ${layout.doc}`)
    expect(layout.small.length === 0, `${width}px: targets under 44px: ${layout.small.join(', ')}`)
    expect(!layout.titleClipped || layout.titleEllipsis === 'ellipsis', `${width}px: room title cut without an ellipsis`)

    // Favourite is session-local and states its pressed state.
    const favorite = page.locator('.room-card__favorite').first()
    await favorite.click()
    expect((await favorite.getAttribute('aria-pressed')) === 'true', `${width}px: favourite pressed state`)

    // Filter sheet: modal, labelled, Escape closes, focus returns to "Lọc"; Apply stays on screen; the query is unchanged.
    const trigger = page.getByRole('button', { name: 'Lọc', exact: true })
    await trigger.click()
    const sheet = page.getByRole('dialog', { name: 'Lọc phòng' })
    await sheet.waitFor()
    await page.evaluate(() => Promise.all(document.querySelector('dialog[open]').getAnimations().map((a) => a.finished)))  // measure after the slide-in
    expect(await page.evaluate(() => document.querySelector('dialog[open]')?.contains(document.activeElement)), `${width}px: focus is not inside the sheet`)
    const apply = sheet.getByRole('button', { name: 'Áp dụng' })
    const box = await apply.boundingBox()
    expect(box && box.y + box.height <= 740 && box.height >= 44, `${width}px: Apply not fully on screen / too small ${JSON.stringify(box)}`)
    await page.keyboard.press('Escape')
    expect(!(await sheet.isVisible()), `${width}px: Escape did not close the filter sheet`)
    expect(await page.evaluate(() => document.activeElement?.textContent?.trim()) === 'Lọc', `${width}px: focus did not return to Lọc`)
    await trigger.click()
    await sheet.getByLabel('Giá tối thiểu (đ/tháng)').fill('3000000')
    await sheet.getByLabel('Tỉnh / thành').fill('Hà Nội')
    const sent = requests.length
    await apply.click()
    await page.waitForSelector('.room-card')
    const query = new URL(requests[sent]).searchParams
    expect(query.get('min_rent_vnd') === '3000000' && query.get('province') === 'Hà Nội' && query.get('sort') === 'newest', `${width}px: filter query ${requests[sent]}`)
    expect(!(await sheet.isVisible()), `${width}px: sheet still open after Apply`)
    results.push({ width, screen: layout.width, smallTargets: layout.small.length })
  }

  // Every sort label fits its control (320 px and 200% zoom on 320/390 px phones = 160/195 px CSS).
  for (const width of [160, 195, 320, 360]) {
    await page.setViewportSize({ width, height: 740 })
    await open('rooms')
    const select = page.getByLabel('Sắp xếp phòng')
    for (const option of await select.evaluate((el) => [...el.options].map((o) => o.value))) {
      await select.selectOption(option)
      const fit = await select.evaluate((el) => {
        const style = getComputedStyle(el)
        const context = document.createElement('canvas').getContext('2d')
        context.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`
        const text = context.measureText(el.options[el.selectedIndex].text).width
        return { text: Math.ceil(text), room: el.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) }
      })
      expect(fit.text <= fit.room, `${width}px: sort label "${option}" needs ${fit.text}px, has ${fit.room}px`)
    }
  }

  // On-screen keyboard: with `interactive-widget=resizes-content` the keyboard shrinks the layout viewport (e.g. 320 x 400).
  // The sheet must still show its title, Close and Apply.
  await page.setViewportSize({ width: 320, height: 400 })
  await open('rooms')
  await page.getByRole('button', { name: 'Lọc', exact: true }).click()
  await page.evaluate(() => Promise.all(document.querySelector('dialog[open]').getAnimations().map((a) => a.finished)))
  await page.getByLabel('Diện tích tối đa (m²)').focus()
  for (const name of ['Đóng', 'Áp dụng', 'Xóa lọc']) {
    const box = await page.getByRole('dialog').getByRole('button', { name }).boundingBox()
    expect(box && box.y >= 0 && box.y + box.height <= 400, `keyboard viewport: "${name}" off screen ${JSON.stringify(box)}`)
  }
  await page.keyboard.press('Escape')
  results.push({ sortLabelsFit: true, keyboardViewport: '320x400' })
  return results
}
