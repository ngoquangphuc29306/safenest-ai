// Browser regression check for the shared bottom navigations (tenant: SafeRoom / Contracts / Account; landlord) at 200% zoom and
// narrow effective viewports: 160/195/215 px (a 320/390/430 px phone at 200%), 320x400 (landscape / keyboard open), 320/390/430.
// Checks: every item has a VISIBLE label; no two labels overlap; no word is broken mid-word; labels stay inside the nav and their
// button column where they have one; names and aria-current are right; every enabled destination is reachable by Tab with a
// visible focus ring; the AI button still navigates. Every request is mocked in the browser (no real service).
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`nav-zoom: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'a@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const json = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  let roles = ['tenant', 'landlord']
  await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (r) => r.request().method() === 'OPTIONS' ? r.fulfill({ status: 204, headers: cors }) : r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(r.request().url().includes('/user') ? user : session) }))
  await page.context().route(`${API}/**`, (r) => {
    const p = new URL(r.request().url()).pathname
    if (r.request().method() === 'OPTIONS') return r.fulfill({ status: 204, headers: cors })
    if (p === '/api/v1/me') return json(r, 200, { user_id: user.id, full_name: 'Nguyễn Văn A', phone: null, phone_sharing_consent_at: null, roles })
    if (p === '/api/v1/rooms' || p === '/api/v1/contracts') return json(r, 200, { items: [], has_more: false })
    return json(r, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
  })
  const signIn = async () => { await page.goto(`${LIVE}/`); await page.evaluate((s) => localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(s)), session) }
  const SIZES = [[160, 600], [195, 600], [215, 600], [320, 400], [320, 780], [390, 780], [430, 780]]

  // Measures every item's visible label (text span or, for the AI item, whichever label is displayed) from the live DOM.
  const measure = (navSelector) => page.evaluate(async (sel) => {
    await Promise.all([...document.querySelectorAll(`${sel} img`)].map((img) => img.decode?.().catch(() => {}))) // alpha measurement needs decoded pixels
    const nav = document.querySelector(sel)
    const navRect = nav.getBoundingClientRect()
    const items = [...nav.querySelectorAll(':scope > button')].map((button) => {
      const rect = button.getBoundingClientRect()
      const candidates = [...button.querySelectorAll('span, img')].filter((el) => {
        if (el.closest('[aria-hidden=true]') || el.matches('svg, svg *, .safe-room__nav-icon, .landlord-navigation__icon, .safe-room__ai-glow, .safe-room__ai-disc')) return false
        const r = el.getBoundingClientRect(), cs = getComputedStyle(el)
        return r.width > 2 && r.height > 2 && cs.visibility !== 'hidden' && cs.display !== 'none' && (el.tagName === 'IMG' || (el.textContent || '').trim())
      })
      const label = candidates.at(-1) || null
      let labelRect = null, fits = true, size = 0, text = ''
      if (label) {
        if (label.tagName === 'IMG') {
          // The label image has transparent padding: measure the pixels a person actually sees (alpha bounding box).
          const w = label.naturalWidth || 132, h = label.naturalHeight || 82, box = label.getBoundingClientRect()
          const canvas = document.createElement('canvas'); canvas.width = w; canvas.height = h
          const ctx = canvas.getContext('2d'); ctx.drawImage(label, 0, 0, w, h)
          const px = ctx.getImageData(0, 0, w, h).data
          let x0 = w, y0 = h, x1 = 0, y1 = 0
          for (let y = 0; y < h; y += 1) for (let x = 0; x < w; x += 1) if (px[(y * w + x) * 4 + 3] > 40) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y) }
          const sx = box.width / w, sy = box.height / h
          labelRect = x1 >= x0 ? { left: box.left + x0 * sx, right: box.left + (x1 + 1) * sx, top: box.top + y0 * sy, bottom: box.top + (y1 + 1) * sy } : box
        } else { const range = document.createRange(); range.selectNodeContents(label); labelRect = range.getBoundingClientRect() }
        text = (label.textContent || '').trim()
        if (label.tagName !== 'IMG') {
          const saved = label.style.overflowWrap; label.style.overflowWrap = 'normal'
          // A word wider than its column would otherwise be broken mid-word. The unbroken label must fit the BUTTON's content column
          // (a flex item can simply overflow its own box, so its own scrollWidth alone proves nothing).
          fits = label.scrollWidth <= label.clientWidth + 0.5 && label.getBoundingClientRect().width <= button.clientWidth - parseFloat(getComputedStyle(button).paddingLeft) - parseFloat(getComputedStyle(button).paddingRight) + 0.5
          label.style.overflowWrap = saved
          size = parseFloat(getComputedStyle(label).fontSize)
        }
      }
      const cs = getComputedStyle(button)
      return { name: button.getAttribute('aria-label') || (button.textContent || '').trim().replace(/\s+/g, ' '), disabled: button.disabled, current: button.getAttribute('aria-current'),
        button: { l: rect.left, r: rect.right, t: rect.top, b: rect.bottom, w: rect.width, h: rect.height },
        label: labelRect ? { l: labelRect.left, r: labelRect.right, t: labelRect.top, b: labelRect.bottom, isImage: label.tagName === 'IMG' } : null, fits, size, text, cursor: cs.cursor }
    })
    // The raised AI disc must not sit on a neighbouring item's icon.
    const disc = nav.querySelector('.safe-room__ai-disc')?.getBoundingClientRect()
    const discOverlaps = disc ? [...nav.querySelectorAll(':scope > button:not(.safe-room__navigation-item--ai) .safe-room__nav-icon')].filter((icon) => {
      const r = icon.getBoundingClientRect(); return Math.min(disc.right, r.right) - Math.max(disc.left, r.left) > 1 && Math.min(disc.bottom, r.bottom) - Math.max(disc.top, r.top) > 1
    }).length : 0
    return { nav: { l: navRect.left, r: navRect.right, t: navRect.top, b: navRect.bottom }, items, vw: innerWidth, discOverlaps }
  }, navSelector)

  const verify = async (tag, navSelector, expectedCount) => {
    const m = await measure(navSelector)
    expect(m.items.length === expectedCount, `${tag}: ${m.items.length} items (expected ${expectedCount})`)
    m.items.forEach((item) => {
      expect(item.label, `${tag}: "${item.name}" has no visible label`)
      expect(item.label.l >= m.nav.l - 1 && item.label.r <= m.nav.r + 1, `${tag}: label of "${item.name}" leaves the screen (${Math.round(item.label.l)}..${Math.round(item.label.r)} of ${m.vw})`)
      expect(item.label.b <= m.nav.b + 1, `${tag}: label of "${item.name}" is cut off by the bottom edge`)
      expect(item.fits, `${tag}: "${item.text}" is wider than its column and would break mid-word`)
      if (!item.label.isImage) expect(item.size >= 10, `${tag}: "${item.name}" label is ${item.size}px (< 10)`)
      expect(item.button.w >= 24 && item.button.h >= 44, `${tag}: "${item.name}" target ${Math.round(item.button.w)}x${Math.round(item.button.h)}`)
    })
    for (let i = 0; i < m.items.length; i += 1) for (let j = i + 1; j < m.items.length; j += 1) {
      const a = m.items[i].label, b = m.items[j].label
      const overlap = Math.min(a.r, b.r) - Math.max(a.l, b.l) > 0.5 && Math.min(a.b, b.b) - Math.max(a.t, b.t) > 0.5
      expect(!overlap, `${tag}: label "${m.items[i].name}" overlaps "${m.items[j].name}"`)
    }
    expect(m.discOverlaps === 0, `${tag}: the AI button covers ${m.discOverlaps} neighbouring icon(s)`)
    expect(m.items.filter((item) => item.current === 'page').length === 1, `${tag}: aria-current must be on exactly one item`)
    return m
  }
  // Tab through the page; every ENABLED destination is reached, with a visible ring inside the screen.
  const tabThrough = async (tag, navSelector, enabled) => {
    await page.evaluate(() => document.activeElement?.blur())
    const reached = []
    for (let i = 0; i < 40 && reached.length < enabled; i += 1) {
      await page.keyboard.press('Tab')
      const info = await page.evaluate((sel) => {
        const el = document.activeElement
        if (!el || !el.closest(sel)) return null
        const cs = getComputedStyle(el), r = el.getBoundingClientRect()
        return { name: el.getAttribute('aria-label') || (el.textContent || '').trim().replace(/\s+/g, ' '), ring: cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) >= 2, inside: r.left >= -1 && r.right <= innerWidth + 1 }
      }, navSelector)
      if (info) { expect(info.ring && info.inside, `${tag}: focus on "${info.name}" has no visible ring or sits off-screen ${JSON.stringify(info)}`); reached.push(info.name) }
    }
    expect(reached.length === enabled, `${tag}: Tab reached ${reached.length} of ${enabled} destinations (${reached.join(', ')})`)
  }

  const results = []
  for (const [w, h] of SIZES) {
    await page.setViewportSize({ width: w, height: h })
    roles = ['tenant', 'landlord']; await signIn()
    // Tenant navigation on three screens (the same component): SafeRoom, Contracts, Account.
    for (const [path, tag] of [['/safe-room', 'saferoom'], ['/contracts', 'contracts'], ['/account', 'account']]) {
      await page.goto(`${LIVE}${path}`); await page.waitForSelector('.safe-room__navigation'); await page.waitForTimeout(400)
      const m = await verify(`${w}x${h} ${tag}`, '.safe-room__navigation', 5)
      if (tag === 'saferoom') {
        const names = m.items.map((item) => item.name)
        expect(JSON.stringify(names) === JSON.stringify(['Trang chủ', 'SafeRoom', 'Rà soát AI', 'Hợp đồng', 'Tài khoản']), `${w}x${h}: destinations/names changed ${JSON.stringify(names)}`)
        await tabThrough(`${w}x${h} saferoom`, '.safe-room__navigation', m.items.filter((item) => !item.disabled).length)
      }
    }
    // The AI destination still navigates (keyboard Enter on the focused button).
    await page.goto(`${LIVE}/safe-room`); await page.waitForSelector('.safe-room__navigation')
    await page.getByRole('button', { name: 'Rà soát AI' }).focus(); await page.keyboard.press('Enter')
    await page.waitForURL(/\/ai-review/, { timeout: 5000 })
    // Landlord navigation.
    roles = ['landlord']; await signIn()
    await page.goto(`${LIVE}/landlord`); await page.waitForSelector('.landlord-navigation'); await page.waitForTimeout(400)
    const lm = await verify(`${w}x${h} landlord`, '.landlord-navigation', 4)
    await tabThrough(`${w}x${h} landlord`, '.landlord-navigation', 3) // the active item is reachable too, the other three are enabled
    results.push({ size: `${w}x${h}`, ok: true, landlordItems: lm.items.length })
  }
  return results
}
