// Browser regression check for the production SafeRoom (Tasks 4–5). Not part of `node --test`: it needs a browser.
// The room API is mocked in the browser (synthetic rooms); nothing reaches a backend. Run against the dev preview:
//   VITE_ENABLE_FRONTEND_PREVIEW=true npx vite --port 5181 --strictPort
//   playwright-cli open --browser=chrome && playwright-cli run-code --filename=tests/browser/saferoom.check.js
// Set globalThis.SAFEROOM_URL to use another origin. Throws on the first failed expectation; returns a summary per width.
async page => {
  const url = globalThis.SAFEROOM_URL || 'http://localhost:5181/safe-room'
  const expect = (ok, message) => { if (!ok) throw new Error(`saferoom: ${message}`) }
  // The full public Room shape (the client validates every field); no image metadata, so no image request is made.
  const room = (i) => ({ listing_id: `00000000-0000-4000-8000-00000000000${i}`, title: `Phòng trọ mẫu số ${i} gần trường đại học, có ban công và chỗ để xe máy`, description: 'Mẫu tổng hợp',
    province: 'Thành phố Hồ Chí Minh', district: `Quận Bình Thạnh phường mẫu số ${i}`, rent_vnd: 3500000 + i * 250000, deposit_vnd: null, area_m2: '25.50',
    availability: 'available', available_from: null, amenities: [], published_at: '2026-11-01T00:00:00Z', images: [], costs: [] })
  let mode = 'rooms'
  const requests = []
  await page.unroute('**/api/v1/rooms**').catch(() => {})
  await page.route('**/api/v1/rooms**', async (route) => {
    requests.push(route.request().url())
    if (mode === 'slow') await new Promise((resolve) => setTimeout(resolve, 400))
    if (mode === 'error') return route.fulfill({ status: 503, contentType: 'application/json', body: '{"error":{"code":"unavailable","message":"x"}}' })
    if (mode === 'empty') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"items":[],"limit":20,"offset":0,"has_more":false}' })
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [1, 2, 3].map(room), limit: 20, offset: 0, has_more: false }) })
  })
  const open = async (next) => { mode = next; await page.goto(url); await page.waitForSelector('.safe-room__listing') }
  const results = []

  for (const width of [320, 360, 375, 390, 430]) {
    await page.setViewportSize({ width, height: 740 })

    // States: loading is announced, empty and error are distinct, retry fetches again.
    await open('slow')
    expect(await page.getByRole('status').filter({ hasText: 'Đang tải' }).count() === 1, `${width}px: loading state not announced`)
    await page.waitForSelector('.room-card:not(.room-card--skeleton)')
    await open('empty')
    await page.getByRole('status').filter({ hasText: 'Chưa có phòng' }).waitFor({ timeout: 3000 }).catch(() => {})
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
    await page.waitForSelector('.room-card:not(.room-card--skeleton)')
    expect(requests.length > before, `${width}px: retry did not request again`)

    // Layout: the screen fills the phone, nothing scrolls sideways, every control is at least 44 x 44.
    const layout = await page.evaluate(() => {
      const screen = document.querySelector('.safe-room').getBoundingClientRect()
      const small = [...document.querySelectorAll('.safe-room button:not([disabled]), .safe-room select, .safe-room__control')]
        .map((el) => [el, el.getBoundingClientRect()]).filter(([, r]) => r.width > 0 && (r.width < 44 || r.height < 44))
        .map(([el, r]) => `${el.className || el.tagName} ${Math.round(r.width)}x${Math.round(r.height)}`)
      const title = document.querySelector('.room-card__title')
      const titleStyle = getComputedStyle(title)
      return { width: Math.round(screen.width), doc: document.documentElement.scrollWidth - document.documentElement.clientWidth, small,
        titleClipped: title.scrollWidth > title.clientWidth || title.scrollHeight > title.clientHeight + 1,
        titleEllipsis: titleStyle.textOverflow === 'ellipsis' || titleStyle.webkitLineClamp !== 'none' }
    })

    // Approved visual direction (Task 5): the title sits below the image, rent is the strongest text, body text is >= 16 px,
    // secondary text >= 14 px, no tall blank card, primary colour #147D64, a quiet AI button.
    const design = await page.evaluate(() => {
      const card = document.querySelector('.room-card')
      const box = (sel) => card.querySelector(sel).getBoundingClientRect()
      const size = (el) => parseFloat(getComputedStyle(el).fontSize)
      const media = box('.room-card__media')
      const title = card.querySelector('.room-card__title')
      const price = card.querySelector('.room-card__price')
      const secondary = [...card.querySelectorAll('.room-card__area, .room-card__location')]
      const last = [...card.querySelectorAll('.room-card__body > *')].pop().getBoundingClientRect()
      const glow = document.querySelector('.safe-room__ai-glow')
      const active = document.querySelector('.safe-room__navigation-item.is-active:not(.safe-room__navigation-item--ai)')
      return {
        titleBelowImage: !!title && title.getBoundingClientRect().top >= media.bottom,
        titleSize: title ? size(title) : 0,
        priceSize: size(price), priceWeight: Number(getComputedStyle(price.querySelector('strong') ?? price).fontWeight),
        secondaryMin: Math.min(...secondary.map(size)), secondaryCount: secondary.length,
        blankBelow: Math.round(card.getBoundingClientRect().bottom - last.bottom),
        statusSize: 0,
        primary: getComputedStyle(document.documentElement).getPropertyValue('--sn-color-primary').trim().toLowerCase(),
        glowOpacity: glow ? Number(getComputedStyle(glow).opacity) : 0,
        activeNavColor: active ? getComputedStyle(active).color : '',
        bodySize: size(document.querySelector('.safe-room--discovery')),
      }
    })
    expect(design.titleBelowImage, `${width}px: room title is not a heading below the image`)
    expect(design.titleSize >= 16 && design.bodySize >= 16, `${width}px: body text under 16px (title ${design.titleSize}, body ${design.bodySize})`)
    expect(design.priceSize >= 18 && design.priceWeight >= 700 && design.priceSize > design.titleSize, `${width}px: rent is not the strongest text`)
    expect(design.secondaryCount === 2 && design.secondaryMin >= 14, `${width}px: area/location under 14px or missing`)
    expect(design.blankBelow <= 24, `${width}px: ${design.blankBelow}px of blank space at the bottom of the card`)
    expect(design.primary === '#147d64', `${width}px: primary colour is ${design.primary}`)
    expect(design.glowOpacity <= 0.3, `${width}px: AI button glow opacity ${design.glowOpacity}`)
    expect(design.activeNavColor === 'rgb(20, 125, 100)', `${width}px: active nav colour ${design.activeNavColor}`)
    expect(layout.width === width, `${width}px: screen is ${layout.width}px wide, not fluid`)
    // Other screens share the `.safe-room` base class (account, contracts, landlord, notifications). On phones the shared base is
    // edge to edge too (iPhone hotfix): no 390 px frame, no white margins on a 430 px phone.
    const sharedBase = await page.evaluate(() => {
      const probe = Object.assign(document.createElement('main'), { className: 'safe-room' })
      document.body.append(probe)
      const probeWidth = Math.round(probe.getBoundingClientRect().width)
      probe.remove()
      return probeWidth
    })
    expect(sharedBase === width, `${width}px: plain .safe-room screen is ${sharedBase}px wide, not edge to edge`)
    expect(layout.doc <= 0, `${width}px: horizontal overflow ${layout.doc}`)
    expect(layout.small.length === 0, `${width}px: targets under 44px: ${layout.small.join(', ')}`)
    expect(!layout.titleClipped || layout.titleEllipsis, `${width}px: room title cut without an ellipsis`)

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
    await page.waitForSelector('.room-card:not(.room-card--skeleton)')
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
        return { text: Math.ceil(text), room: el.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight), size: parseFloat(style.fontSize), leftPad: parseFloat(style.paddingLeft), chevronLeft: (el.parentElement.querySelector('svg:last-of-type')?.getBoundingClientRect().left ?? Infinity) - el.getBoundingClientRect().left }
      })
      expect(fit.text <= fit.room, `${width}px: sort label "${option}" needs ${fit.text}px, has ${fit.room}px`)
      expect(fit.size >= 16, `${width}px: sort select text is ${fit.size}px (< 16: iOS zooms the page on focus)`)
      // The longest label must also stop before the chevron that sits on the right (nothing overlaps).
      expect(parseFloat(String(fit.leftPad ?? 0)) + fit.text <= fit.chevronLeft + 0.5, `${width}px: sort label "${option}" runs into the chevron`)
    }
  }

  // Shared bottom navigation reflows at 200% zoom: labels neither overlap nor leave the screen.
  for (const width of [160, 195, 215, 320]) {
    await page.setViewportSize({ width, height: 600 })
    await open('empty')
    const nav = await page.evaluate((w) => {
      const boxes = [...document.querySelectorAll('.safe-room__navigation-item:not(.safe-room__navigation-item--ai) > span:last-child')].map((s) => s.getBoundingClientRect())
      return { overlaps: boxes.filter((b, i) => i > 0 && b.left < boxes[i - 1].right - 0.5).length, offscreen: boxes.filter((b) => b.left < -0.5 || b.right > w + 0.5).length }
    }, width)
    expect(nav.overlaps === 0 && nav.offscreen === 0, `${width}px: bottom navigation labels ${JSON.stringify(nav)}`)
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

  // Helpful states: a titled empty state that offers to clear active filters (and does), a titled error, loading placeholders
  // that are hidden from screen readers, and state text at body size.
  await page.setViewportSize({ width: 390, height: 844 })
  await open('slow')
  const loading = await page.evaluate(() => ({ skeletons: document.querySelectorAll('.room-card--skeleton').length,
    hidden: [...document.querySelectorAll('.room-card--skeleton')].every((el) => el.closest('[aria-hidden="true"]')) }))
  expect(loading.skeletons > 0 && loading.hidden, `loading placeholders ${JSON.stringify(loading)}`)
  await page.waitForSelector('.room-card:not(.room-card--skeleton)')
  await page.getByRole('button', { name: 'Lọc', exact: true }).click()
  await page.getByLabel('Giá tối thiểu (đ/tháng)').fill('90000000')
  mode = 'empty'
  await page.getByRole('dialog').getByRole('button', { name: 'Áp dụng' }).click()
  const empty = page.getByRole('status').filter({ hasText: 'Chưa có phòng phù hợp' })
  await empty.waitFor()
  expect(await empty.getByRole('heading', { name: 'Chưa có phòng phù hợp' }).count() === 1, 'empty state has no heading')
  expect(parseFloat(await empty.locator('p').first().evaluate((el) => getComputedStyle(el).fontSize)) >= 16, 'empty state text under 16px')
  const sentClear = requests.length
  mode = 'rooms'
  await empty.getByRole('button', { name: 'Xóa bộ lọc' }).click()
  await page.waitForSelector('.room-card:not(.room-card--skeleton)')
  expect(!new URL(requests[sentClear]).searchParams.has('min_rent_vnd'), 'clearing from the empty state kept the filter')
  // The button that was pressed disappears: focus moves to the results, not back to the top of the page.
  expect(await page.evaluate(() => document.activeElement?.classList.contains('safe-room__listing')), 'focus lost after "Xóa bộ lọc"')
  // Screen readers: no live region around the whole list (cards are not read out), one short result count instead.
  const live = await page.evaluate(() => ({
    listLive: document.querySelector('.safe-room__listing').getAttribute('aria-live'),
    count: [...document.querySelectorAll('.safe-room [role="status"]')].map((el) => el.textContent.trim()),
  }))
  expect(live.listLive === null, `the room list is a live region (${live.listLive})`)
  expect(live.count.length === 1 && live.count[0] === 'Đang hiển thị 3 phòng', `result announcement ${JSON.stringify(live.count)}`)
  await open('empty')
  expect(await page.getByRole('button', { name: 'Xóa bộ lọc' }).count() === 0, 'clear-filters offered with no filter active')
  await open('error')
  expect(await page.getByRole('alert').getByRole('heading', { name: 'Không tải được danh sách phòng' }).count() === 1, 'error state has no heading')
  mode = 'rooms'
  await page.getByRole('button', { name: 'Thử lại' }).click()
  await page.waitForSelector('.room-card:not(.room-card--skeleton)')
  expect(await page.evaluate(() => document.activeElement?.classList.contains('safe-room__listing')), 'focus lost after "Thử lại"')
  results.push({ sortLabelsFit: true, keyboardViewport: '320x400', states: 'ok' })
  return results
}
