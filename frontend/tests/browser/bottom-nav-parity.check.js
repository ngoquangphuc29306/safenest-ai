// Browser check: the tenant Home and SafeRoom show ONE bottom navigation (src/components/TenantBottomNavigation.tsx). Both screens are opened
// in the same viewport and the nav, its five buttons, icons, labels and the raised AI button are compared with getBoundingClientRect()
// (within 1 px) at 320/360/390/430 px and at the 200%-zoom widths 160/195/215 px. Also: same icon assets, same active-state style,
// nav touches the viewport bottom, a simulated safe area pads both equally, no sideways overflow, content ends above the bar.
// Guards PR #32's regression: the AI disc is position:absolute and centred on the nav's third column on Home.
// Not part of `node --test`. MOCKED: Supabase auth and every API request are answered in the browser; nothing reaches a real host.
// Same server as tenant-home (preview OFF):
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli -s=nav open --browser=chrome   (or --browser=webkit) && playwright-cli -s=nav run-code --filename=tests/browser/bottom-nav-parity.check.js
// Optional globals: LIVE_URL, NAV_COMPARE_DIR (writes <engine>-<width>.png: Home crop above SafeRoom crop, outside the repo),
// NAV_PARITY_SOFT=true (collect failures instead of throwing, to measure an older build). Returns { failures, rows }.
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SHOTS = globalThis.NAV_COMPARE_DIR || ''
  const SOFT = Boolean(globalThis.NAV_PARITY_SOFT)
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const failures = []
  const expect = (ok, message) => { if (ok) return; if (SOFT) { failures.push(message); return } throw new Error(`bottom-nav-parity: ${message}`) }
  const close = (a, b, what) => expect(Math.abs(a - b) <= 1, `${what}: Home ${Math.round(a * 100) / 100} vs SafeRoom ${Math.round(b * 100) / 100}`)
  const engine = page.context().browser().browserType().name()
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'nguoi.thue@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const respond = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const rooms = Array.from({ length: 12 }, (_unused, index) => ({
    listing_id: `00000000-0000-4000-8000-${String(index + 1).padStart(12, '0')}`, title: `Phòng trọ số ${index + 1} gần trường đại học, có ban công và chỗ để xe máy`,
    description: 'Mô tả', province: 'Thành phố Hồ Chí Minh', district: `Quận Bình Thạnh số ${index + 1}`, rent_vnd: 2500000 + index * 250000, deposit_vnd: null,
    area_m2: '25.50', availability: 'available', available_from: null, amenities: [], published_at: '2026-11-05T03:00:00Z', images: [], costs: [],
  }))
  await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => route.request().method() === 'OPTIONS'
    ? route.fulfill({ status: 204, headers: cors })
    : route.fulfill({ status: 200, headers: cors, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) }))
  await page.context().route(`${API}/**`, (route) => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (path === '/api/v1/me') return respond(route, 200, { user_id: user.id, full_name: 'Người Thuê', phone: null, phone_sharing_consent_at: null, roles: ['tenant'] })
    if (path === '/api/v1/rooms') {
      const limit = Number(url.searchParams.get('limit')), offset = Number(url.searchParams.get('offset'))
      return respond(route, 200, { items: rooms.slice(offset, offset + limit), limit, offset, has_more: offset + limit < rooms.length })
    }
    return respond(route, 404, { error: { code: 'RESOURCE_NOT_ACCESSIBLE', message: 'x', request_id: 'r' } })
  })
  await page.goto(`${LIVE}/`)
  await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, session)

  const open = async (which) => {
    await page.goto(`${LIVE}/${which === 'home' ? 'home' : 'safe-room'}`)
    if (which === 'home') await page.waitForFunction(() => document.querySelectorAll('.live-home__rooms article.home-room-card').length === 5)
    else await page.waitForFunction(() => !document.querySelector('.safe-room .sn-status--loading') && !!document.querySelector('.safe-room__listing'))
    // Settled: images decoded, fonts ready, the nav no longer moves between two frames.
    await page.evaluate(async () => { await document.fonts.ready; await Promise.all([...document.querySelectorAll('nav[aria-label="Điều hướng chính"] img')].map((img) => img.decode().catch(() => {}))) })
    await page.waitForFunction(() => new Promise((resolve) => { const read = () => JSON.stringify(document.querySelector('nav[aria-label="Điều hướng chính"]').getBoundingClientRect()); const a = read(); requestAnimationFrame(() => requestAnimationFrame(() => resolve(a === read()))) }))
  }
  // Everything is read from the DOM the same way on both screens; only the markup of the nav (not its class names) is assumed:
  // five buttons, the third raised AI one with an element whose class contains "ai-disc".
  const measure = () => page.evaluate(() => {
    const nav = document.querySelector('nav[aria-label="Điều hướng chính"]')
    const box = (el) => { const r = el.getBoundingClientRect(); return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height } }
    const navStyle = getComputedStyle(nav)
    const buttons = [...nav.querySelectorAll(':scope > button')]
    const items = buttons.map((button, index) => {
      const ai = index === 2
      const disc = ai ? button.querySelector('[class*="ai-disc"]') : null
      const icon = ai ? disc : button.querySelector('svg, img')
      const spans = [...button.querySelectorAll(':scope > span')]
      const labelImage = ai ? button.querySelector('[class*="ai-label-image"]') : null
      const label = labelImage && getComputedStyle(labelImage).display !== 'none' ? labelImage : spans[spans.length - 1]
      const labelStyle = getComputedStyle(label)
      // Vite inlines small SVGs as data: URIs, so a long source is reduced to its length and a checksum.
      const assets = [...button.querySelectorAll('img')].map((img) => { const src = new URL(img.currentSrc).pathname; let sum = 0; for (const ch of src) sum = (sum * 31 + ch.charCodeAt(0)) >>> 0; return src.length > 120 ? `inline:${src.length}:${sum}` : src })
      const svg = ai ? '' : [...button.querySelectorAll('svg')].map((node) => node.innerHTML).join('|')
      const style = getComputedStyle(button)
      return {
        box: box(button), icon: box(icon), label: box(label), labelIsImage: label.tagName === 'IMG', assets, svg,
        current: button.getAttribute('aria-current'), ariaLabel: button.getAttribute('aria-label'), disabled: button.disabled,
        color: style.color, weight: style.fontWeight, size: style.fontSize, labelColor: labelStyle.color,
        ...(ai ? { ring: box(disc.parentElement), ringPosition: getComputedStyle(disc.parentElement).position, disc: box(disc), glow: box(button.querySelector('[class*="ai-glow"]')) } : {}),
      }
    })
    const padL = parseFloat(navStyle.paddingLeft), padR = parseFloat(navStyle.paddingRight), navBox = box(nav)
    const column = (navBox.width - padL - padR) / 5
    return {
      nav: navBox, position: navStyle.position, paddingBottom: parseFloat(navStyle.paddingBottom), innerHeight, innerWidth, clientWidth: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth, thirdColumnCentre: navBox.left + padL + column * 2.5, items,
    }
  })
  const clip = (nav) => ({ x: 0, y: Math.max(0, Math.floor(nav.top - 44)), width: Math.ceil(page.viewportSize().width), height: Math.ceil(page.viewportSize().height - Math.max(0, Math.floor(nav.top - 44))) })
  const shots = {}
  const rows = []

  for (const width of [320, 360, 390, 430, 160, 195, 215]) {
    const zoom = width < 300
    await page.setViewportSize({ width, height: 780 })
    await open('saferoom')
    await page.evaluate(() => window.scrollTo(0, 0))
    const sr = await measure()
    // SafeRoom: the listing scrolled to its end ends above the bar.
    const srEnd = await page.evaluate(() => { const list = document.querySelector('.safe-room__listing'); list.scrollTop = list.scrollHeight; const last = list.lastElementChild.getBoundingClientRect().bottom; return { last, navTop: document.querySelector('nav[aria-label="Điều hướng chính"]').getBoundingClientRect().top } })
    if (SHOTS) { await page.evaluate(() => { document.querySelector('.safe-room__listing').scrollTop = 0 }); shots.sr = await page.screenshot({ clip: clip(sr.nav) }) }
    await page.addStyleTag({ content: ':root { --sn-safe-bottom: 34px !important; }' })
    const srSafe = await measure()

    await open('home')
    await page.evaluate(() => window.scrollTo(0, 0))
    const home = await measure()
    if (SHOTS) shots.home = await page.screenshot({ clip: clip(home.nav) })
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
    await page.waitForFunction(() => Math.abs(window.scrollY + innerHeight - document.documentElement.scrollHeight) < 1)
    const homeEnd = await page.evaluate(() => ({ last: document.querySelector('.home-guide').getBoundingClientRect().bottom, navTop: document.querySelector('nav[aria-label="Điều hướng chính"]').getBoundingClientRect().top }))
    await page.addStyleTag({ content: ':root { --sn-safe-bottom: 34px !important; }' })
    const homeSafe = await measure()
    const tag = `${width}px ${engine}`

    // Nav box.
    expect(home.position === 'fixed', `${tag}: Home nav is ${home.position}, not fixed`)
    for (const key of ['left', 'top', 'bottom', 'width', 'height']) close(home.nav[key], sr.nav[key], `${tag} nav ${key}`)
    close(home.nav.bottom, home.innerHeight, `${tag} Home nav bottom vs viewport bottom`)
    close(sr.nav.bottom, sr.innerHeight, `${tag} SafeRoom nav bottom vs viewport bottom`)
    close(home.nav.width, home.clientWidth, `${tag} Home nav width vs viewport`)
    // Safe area: the same extra padding and height on both, still touching the bottom.
    close(homeSafe.paddingBottom, srSafe.paddingBottom, `${tag} safe-area padding`)
    close(homeSafe.nav.height, srSafe.nav.height, `${tag} safe-area nav height`)
    close(homeSafe.nav.bottom, homeSafe.innerHeight, `${tag} safe-area Home nav bottom`)
    expect(homeSafe.nav.height - home.nav.height >= 33 && srSafe.nav.height - sr.nav.height >= 33, `${tag}: the simulated safe area did not grow the bars`)
    // Buttons, icons, labels.
    home.items.forEach((item, index) => {
      const ref = sr.items[index]
      for (const key of ['left', 'top', 'width', 'height']) close(item.box[key], ref.box[key], `${tag} button ${index} ${key}`)
      // Buttons 0 and 1 are active on one screen and not on the other: their icon (27 px filled vs 22 px outline) and bold label differ by
      // design, so only what the active state does not change is compared (bottom edges, centres, label row).
      const swapped = index < 2
      for (const key of swapped ? ['bottom'] : ['left', 'top', 'width', 'height']) close(item.icon[key], ref.icon[key], `${tag} icon ${index} ${key}`)
      for (const key of swapped ? ['top', 'height'] : ['left', 'top', 'width', 'height']) close(item.label[key], ref.label[key], `${tag} label ${index} ${key}`)
      if (swapped) { close((item.icon.left + item.icon.right) / 2, (ref.icon.left + ref.icon.right) / 2, `${tag} icon ${index} centre`); close((item.label.left + item.label.right) / 2, (ref.label.left + ref.label.right) / 2, `${tag} label ${index} centre`) }
      close(item.label.top - item.icon.bottom, ref.label.top - ref.icon.bottom, `${tag} icon->label gap ${index}`)
      expect(item.ariaLabel === ref.ariaLabel && item.labelIsImage === ref.labelIsImage, `${tag} button ${index}: aria-label/label kind differ (${item.ariaLabel}/${ref.ariaLabel})`)
      if (index !== 2) expect(item.label.top >= item.icon.bottom - 1, `${tag} button ${index}: label sits above its icon`)
      expect(item.box.width >= 24 && item.box.height >= 44, `${tag} button ${index} tap target ${item.box.width}x${item.box.height}`)
      expect(item.label.left >= item.box.left - 1 && item.label.right <= item.box.right + 1 || item.labelIsImage, `${tag} button ${index}: label wider than its button`)
    })
    // Same assets for the corresponding icon: indexes 2-4 are inactive-or-AI on both screens; 0/1 swap active state (Home vs SafeRoom active).
    for (const index of [2, 3, 4]) expect(JSON.stringify([home.items[index].assets, home.items[index].svg]) === JSON.stringify([sr.items[index].assets, sr.items[index].svg]), `${tag} icon ${index} assets differ: ${JSON.stringify(home.items[index].assets)} vs ${JSON.stringify(sr.items[index].assets)}`)
    expect(home.items[1].assets.length === 1 && sr.items[1].assets.length === 1 && home.items[1].assets[0] !== sr.items[1].assets[0], `${tag}: Home inactive SafeRoom icon should differ from SafeRoom's active one`)
    expect(home.items[1].assets[0].length > 0, `${tag}: Home inactive bed icon is not logo_saferoom_0`)
    expect(sr.items[1].assets[0].length > 0, `${tag}: SafeRoom active bed icon is not the active asset`)
    expect(home.items[0].assets.length === 0 && sr.items[0].assets.length === 0 && home.items[0].svg.length > 0 && sr.items[0].svg.length > 0 && home.items[0].svg !== sr.items[0].svg, `${tag}: home icon: active Home svg must differ from inactive SafeRoom svg`)
    // Active state: aria-current on the right button; its colour/weight/size equal the other screen's active button; inactive ones equal too.
    expect(home.items.findIndex((item) => item.current === 'page') === 0, `${tag}: Home aria-current`)
    expect(sr.items.findIndex((item) => item.current === 'page') === 1, `${tag}: SafeRoom aria-current`)
    expect(home.items.filter((item) => item.current === 'page').length === 1 && sr.items.filter((item) => item.current === 'page').length === 1, `${tag}: aria-current count`)
    const style = (item) => `${item.color}/${item.weight}/${item.size}/${item.labelColor}`
    expect(style(home.items[0]) === style(sr.items[1]), `${tag}: active style differs: Home ${style(home.items[0])} vs SafeRoom ${style(sr.items[1])}`)
    for (const index of [2, 3, 4]) expect(style(home.items[index]) === style(sr.items[index]), `${tag}: inactive style ${index} differs: ${style(home.items[index])} vs ${style(sr.items[index])}`)
    expect(style(home.items[1]) === style(home.items[3]), `${tag}: Home inactive SafeRoom button is styled unlike another inactive button`)
    // The AI button: absolute disc, centred on the third column and on its button, same gap to the label, not covering neighbours.
    const ai = home.items[2], aiRef = sr.items[2]
    expect(ai.ringPosition === 'absolute', `${tag}: Home AI disc position is ${ai.ringPosition} (must be absolute)`)
    close((ai.disc.left + ai.disc.right) / 2, home.thirdColumnCentre, `${tag} Home AI disc centre vs third column centre`)
    close((ai.disc.left + ai.disc.right) / 2, (ai.box.left + ai.box.right) / 2, `${tag} Home AI disc centre vs its button centre`)
    close((ai.disc.left + ai.disc.right) / 2, (aiRef.disc.left + aiRef.disc.right) / 2, `${tag} AI disc centre vs SafeRoom's`)
    close(ai.disc.top, aiRef.disc.top, `${tag} AI disc top`); close(ai.disc.width, aiRef.disc.width, `${tag} AI disc width`)
    close(ai.ring.top, aiRef.ring.top, `${tag} AI ring top`); close(ai.ring.width, aiRef.ring.width, `${tag} AI ring width`)
    close(ai.glow.width, aiRef.glow.width, `${tag} AI glow width`); close(ai.glow.top, aiRef.glow.top, `${tag} AI glow top`)
    close(ai.label.top - ai.disc.bottom, aiRef.label.top - aiRef.disc.bottom, `${tag} AI disc->label gap`)
    close(ai.label.bottom, aiRef.label.bottom, `${tag} AI label bottom (not pushed down)`)
    expect(JSON.stringify(ai.assets) === JSON.stringify(aiRef.assets) && ai.assets.length === 3, `${tag} AI assets ${JSON.stringify(ai.assets)} vs ${JSON.stringify(aiRef.assets)}`)
    const [, second, , fourth] = home.items
    expect(ai.disc.left >= second.box.right - 1 && ai.disc.right <= fourth.box.left + 1 || zoom, `${tag}: the AI disc overlaps a neighbouring button`)
    // Overflow and content behind the bar.
    expect(zoom || home.scrollWidth <= home.clientWidth, `${tag}: Home scrolls sideways (${home.scrollWidth} > ${home.clientWidth})`)
    expect(home.nav.left >= -0.5 && home.nav.right <= home.innerWidth + 0.5 && sr.nav.right <= sr.innerWidth + 0.5, `${tag}: nav sticks out of the viewport`)
    expect(homeEnd.last <= homeEnd.navTop + 0.5, `${tag}: the rental guide ends at ${homeEnd.last}, behind the bar at ${homeEnd.navTop}`)
    expect(srEnd.last <= srEnd.navTop + 0.5, `${tag}: the last SafeRoom card ends at ${srEnd.last}, behind the bar at ${srEnd.navTop}`)

    if (SHOTS) {
      const named = async (label, buffer) => `<figure><figcaption>${label}</figcaption><img src="data:image/png;base64,${buffer.toString('base64')}"></figure>`
      const compare = await page.context().newPage()
      await compare.setContent(`<body style="margin:0;padding:8px;background:#ddd;font:12px sans-serif;width:${width + 16}px"><style>figure{margin:0 0 8px}figcaption{font-weight:700;padding:2px 0}img{display:block;background:#fff}</style>${await named(`${engine} ${width}px - HOME (preview off)`, shots.home)}${await named(`${engine} ${width}px - SAFEROOM`, shots.sr)}</body>`)
      await compare.screenshot({ path: `${SHOTS}/${engine}-${width}.png`, fullPage: true })
      await compare.close()
    }
    rows.push({ width, navTop: [home.nav.top, sr.nav.top], navH: [home.nav.height, sr.nav.height], aiCentreErr: Math.abs((ai.disc.left + ai.disc.right) / 2 - home.thirdColumnCentre), aiDiscTop: [ai.disc.top, aiRef.disc.top], aiGap: [ai.label.top - ai.disc.bottom, aiRef.label.top - aiRef.disc.bottom], gaps: home.items.map((item, index) => [Math.round((item.label.top - item.icon.bottom) * 10) / 10, Math.round((sr.items[index].label.top - sr.items[index].icon.bottom) * 10) / 10]), safeH: [homeSafe.nav.height, srSafe.nav.height], overflow: home.scrollWidth - home.clientWidth })
  }
  return { engine, failures, rows }
}
