// Final mobile audit (Batch 3B): walks EVERY production-facing screen in a real browser at several phone widths and checks, from
// the live DOM and Chrome's accessibility tree: one <h1>, no skipped heading levels, an accessible name on every control and
// image, ids referenced by aria-* exist, no duplicate ids, no positive tabindex, text contrast (AA), 44 px targets, 12 px text,
// 16 px inputs, no sideways scroll. Not part of `node --test`. EVERY request is mocked in the browser; no real service is reached.
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome && playwright-cli run-code --filename=tests/browser/final-audit.check.js
// Returns { findings: [...], screens: n }; set globalThis.AUDIT_STRICT = true to throw on the first finding.
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const WIDTHS = globalThis.AUDIT_WIDTHS || [320, 390, 430]
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'nguoi.dung@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const json = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})
  const CID = '11111111-1111-4111-8111-111111111111', RID = '22222222-2222-4222-8222-222222222222'
  const mock = { roles: ['tenant', 'landlord'], me: 'ok', rooms: 'list', contracts: 'list', review: null }
  const room = (i) => ({ listing_id: `00000000-0000-4000-8000-00000000000${i}`, title: `Phòng trọ mẫu số ${i} gần trường đại học, có ban công`, description: 'Mẫu', province: 'Thành phố Hồ Chí Minh', district: `Quận ${i}`, rent_vnd: 3500000 + i * 250000, area_m2: '25.50', deposit_vnd: null, availability: 'available', available_from: null, amenities: [], published_at: '2026-11-01T00:00:00Z', costs: [], images: [] })
  await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {}) // page-level routes of other checks would override the context routes below
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => route.request().method() === 'OPTIONS' ? route.fulfill({ status: 204, headers: cors }) : route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) }))
  await page.context().route(`${API}/**`, (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (path === '/api/v1/me') return mock.me === 'error' ? json(route, 503, { error: { code: 'SERVICE_UNAVAILABLE', message: 'x' } }) : json(route, 200, { user_id: user.id, full_name: 'Nguyễn Thị Minh Anh', phone: '0901234567', phone_sharing_consent_at: null, roles: mock.roles })
    if (path === '/api/v1/rooms') return mock.rooms === 'error' ? json(route, 503, { error: { code: 'SERVICE_UNAVAILABLE', message: 'x' } }) : mock.rooms === 'empty' ? json(route, 200, { items: [], has_more: false }) : json(route, 200, { items: [1, 2, 3].map(room), has_more: false })
    if (path.startsWith('/api/v1/reviews/')) return json(route, 200, mock.review)
    if (path === '/api/v1/contracts') return mock.contracts === 'error' ? json(route, 503, { error: { code: 'SERVICE_UNAVAILABLE', message: 'x' } }) : mock.contracts === 'empty' ? json(route, 200, { items: [], has_more: false }) : json(route, 200, { has_more: false, items: [{ contract_id: CID, original_filename: 'Hợp đồng thuê phòng trọ số 12.pdf', size_bytes: 1834000, created_at: '2026-11-10T08:30:00Z' }] })
    if (path === `/api/v1/contracts/${CID}/reviews`) return json(route, 200, { items: [mock.review], has_more: false })
    return json(route, 404, { error: { code: 'NOT_FOUND', message: 'x' } })
  })
  await page.goto(`${LIVE}/`)
  const fixtures = await page.evaluate(async () => { const m = await import('/src/features/contract-review/devPreviewData.ts'); return Object.fromEntries(m.devScenarios.map((s) => [s.id, s.review])) })
  const dto = (id) => ({ ...fixtures[id], review_id: RID, contract_id: CID })
  const signIn = async () => { await page.goto(`${LIVE}/`); await page.evaluate((s) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(s)) }, session) }
  const signOut = async () => { await page.goto(`${LIVE}/`); await page.evaluate(() => localStorage.clear()) }

  const findings = []
  let screens = 0
  const audit = async (label, width) => {
    screens += 1
    const result = await page.evaluate(() => {
      const issues = []
      const main = document.querySelector('main') || document.body
      const visible = (el) => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el); return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && !el.closest('[hidden]') && !el.closest('dialog:not([open])') }
      const text = (el) => (el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') && el.getAttribute('aria-labelledby').split(/\s+/).map((id) => document.getElementById(id)?.textContent || '').join(' ') || el.textContent || el.getAttribute('title') || '').replace(/\s+/g, ' ').trim()
      // Headings.
      const headings = [...main.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(visible)
      const h1s = headings.filter((h) => h.tagName === 'H1')
      if (h1s.length !== 1) issues.push(`h1 count ${h1s.length}`)
      let last = 0
      headings.forEach((h) => { const level = Number(h.tagName[1]); if (last && level > last + 1) issues.push(`heading skips h${last}->h${level}: "${h.textContent.trim().slice(0, 30)}"`); last = level })
      // Accessible names.
      const nameless = [...main.querySelectorAll('button, a[href], input:not([type=hidden]), select, textarea, [role=button], [role=switch], [role=radio], [role=checkbox]')].filter(visible).filter((el) => {
        if (el.matches('input, select, textarea')) { const labelled = el.labels?.length || el.getAttribute('aria-label') || el.getAttribute('aria-labelledby'); return !labelled }
        return !text(el)
      })
      nameless.forEach((el) => issues.push(`no accessible name: <${el.tagName.toLowerCase()} class="${(el.className || '').toString().slice(0, 30)}">`));
      [...main.querySelectorAll('img')].filter((img) => img.getAttribute('alt') === null && img.getAttribute('role') !== 'presentation').forEach((img) => issues.push(`img without alt: ${img.getAttribute('src')?.slice(-24)}`))
      // ids and references.
      const ids = [...document.querySelectorAll('[id]')].map((el) => el.id)
      ids.filter((id, i) => ids.indexOf(id) !== i).forEach((id) => issues.push(`duplicate id "${id}"`))
      document.querySelectorAll('[aria-describedby],[aria-labelledby],[aria-controls]').forEach((el) => {
        for (const attr of ['aria-describedby', 'aria-labelledby', 'aria-controls']) (el.getAttribute(attr) || '').split(/\s+/).filter(Boolean).forEach((id) => { if (!document.getElementById(id)) issues.push(`${attr} -> missing #${id}`) })
      })
      document.querySelectorAll('[tabindex]').forEach((el) => { if (Number(el.getAttribute('tabindex')) > 0) issues.push('positive tabindex') })
      // Layout facts.
      if (document.documentElement.scrollWidth - innerWidth > 0) issues.push(`sideways scroll ${document.documentElement.scrollWidth - innerWidth}px`)
      const controls = [...main.querySelectorAll('button, a[href], select, input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=hidden]), textarea')].filter(visible)
      controls.forEach((el) => { const r = el.getBoundingClientRect(); if (r.width < 44 || r.height < 44) issues.push(`target ${Math.round(r.width)}x${Math.round(r.height)}: ${text(el).slice(0, 24)}`) })
      const texts = [...main.querySelectorAll('*')].filter((el) => visible(el) && [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))
      texts.forEach((el) => { const px = parseFloat(getComputedStyle(el).fontSize); if (px < 12) issues.push(`text ${px}px: ${el.textContent.trim().slice(0, 24)}`) })
      main.querySelectorAll('input:not([type=checkbox]):not([type=radio]):not([type=file]), select, textarea').forEach((el) => { if (visible(el) && parseFloat(getComputedStyle(el).fontSize) < 16) issues.push(`input ${getComputedStyle(el).fontSize} (iOS zoom): ${el.name || el.id}`) })
      // Contrast (AA): text against the first opaque ancestor background.
      const rgb = (v) => (v.match(/[\d.]+/g) || []).map(Number)
      const lum = ([r, g, b]) => { const f = (c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4 }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b) }
      const bg = (el) => { for (let e = el; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c.length === 3 || (c.length === 4 && c[3] > 0.6)) return c.slice(0, 3) } return [255, 255, 255] }
      const seen = new Set()
      texts.forEach((el) => {
        if (el.closest('button:disabled, [aria-disabled=true]')) return
        const cs = getComputedStyle(el); const a = lum(rgb(cs.color)), b = lum(bg(el)); const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
        const large = parseFloat(cs.fontSize) >= 24 || (parseFloat(cs.fontSize) >= 18.66 && Number(cs.fontWeight) >= 700)
        const key = `${cs.color}|${cs.backgroundColor}|${el.textContent.trim().slice(0, 12)}`
        if (ratio < (large ? 3 : 4.5) && !seen.has(key)) { seen.add(key); issues.push(`contrast ${ratio.toFixed(2)}: "${el.textContent.trim().slice(0, 28)}"`) }
      })
      return issues
    })
    result.forEach((issue) => findings.push(`${width}px ${label}: ${issue}`))
  }
  const step = async (label, fn, widths = WIDTHS) => {
    for (const width of widths) {
      await page.setViewportSize({ width, height: 780 })
      try { await fn(); await page.waitForTimeout(350); await audit(label, width) } catch (e) { findings.push(`${width}px ${label}: STEP FAILED ${String(e.message).split('\n')[0].slice(0, 90)}`) }
    }
  }

  // Public / auth screens.
  await step('onboarding', async () => { await signOut(); await page.goto(`${LIVE}/`); await page.getByRole('button', { name: /Đăng nhập/ }).first().waitFor({ timeout: 6000 }) })
  await step('login', async () => { await signOut(); await page.goto(`${LIVE}/`); await page.getByRole('button', { name: /Đăng nhập/ }).first().click(); await page.getByRole('heading', { level: 1, name: 'Đăng nhập' }).waitFor() })
  await step('register', async () => { await signOut(); await page.goto(`${LIVE}/`); await page.getByRole('button', { name: /Đăng nhập/ }).first().click(); await page.getByRole('button', { name: 'Đăng ký ngay' }).click(); await page.getByRole('heading', { level: 1, name: 'Tạo tài khoản' }).waitFor() })
  await step('forgot password', async () => { await signOut(); await page.goto(`${LIVE}/`); await page.getByRole('button', { name: /Đăng nhập/ }).first().click(); await page.getByRole('button', { name: 'Quên mật khẩu?' }).click(); await page.getByRole('heading', { level: 1 }).first().waitFor() })
  await step('role selection', async () => { mock.roles = []; await signIn(); await page.goto(`${LIVE}/account`); await page.getByRole('heading', { level: 1 }).first().waitFor() })
  await step('account error', async () => { mock.roles = ['tenant']; mock.me = 'error'; await signIn(); await page.goto(`${LIVE}/account`); await page.getByRole('button', { name: /Thử lại/ }).waitFor(); mock.me = 'ok' })
  // Tenant.
  mock.roles = ['tenant', 'landlord']
  await step('saferoom populated', async () => { mock.rooms = 'list'; await signIn(); await page.goto(`${LIVE}/safe-room`); await page.waitForSelector('.room-card') })
  await step('saferoom empty', async () => { mock.rooms = 'empty'; await signIn(); await page.goto(`${LIVE}/safe-room`); await page.getByRole('status').filter({ hasText: 'Chưa có phòng' }).first().waitFor() })
  await step('saferoom error', async () => { mock.rooms = 'error'; await signIn(); await page.goto(`${LIVE}/safe-room`); await page.getByRole('alert').first().waitFor(); mock.rooms = 'list' })
  await step('saferoom filter sheet', async () => { mock.rooms = 'list'; await signIn(); await page.goto(`${LIVE}/safe-room`); await page.waitForSelector('.room-card'); await page.getByRole('button', { name: /Lọc/ }).first().click(); await page.getByRole('dialog').waitFor() })
  await step('ai upload', async () => { await signIn(); await page.goto(`${LIVE}/ai-review`); await page.getByRole('heading', { level: 1 }).first().waitFor() })
  await step('ai status processing', async () => { mock.review = dto('processing'); await signIn(); await page.goto(`${LIVE}/ai-review?review=${RID}`); await page.getByRole('heading', { name: 'Đang xử lý' }).waitFor() })
  await step('ai report', async () => { mock.review = dto('v11-needs-attention'); await signIn(); await page.goto(`${LIVE}/ai-review?review=${RID}`); await page.getByRole('button', { name: 'Xem báo cáo' }).click(); await page.getByRole('heading', { level: 1, name: 'Báo cáo chi tiết' }).waitFor(); await page.evaluate(() => document.querySelectorAll('details').forEach((d) => { d.open = true })) })
  await step('contracts list', async () => { mock.contracts = 'list'; mock.review = dto('v11-needs-attention'); await signIn(); await page.goto(`${LIVE}/contracts`); await page.locator('.saved-contract-card').first().waitFor() })
  await step('contracts empty', async () => { mock.contracts = 'empty'; await signIn(); await page.goto(`${LIVE}/contracts`); await page.getByRole('status').filter({ hasText: 'Chưa có hợp đồng' }).first().waitFor() })
  await step('contracts error', async () => { mock.contracts = 'error'; await signIn(); await page.goto(`${LIVE}/contracts`); await page.getByRole('alert').first().waitFor(); mock.contracts = 'list' })
  await step('account tenant', async () => { await signIn(); await page.goto(`${LIVE}/account`); await page.getByRole('heading', { level: 1 }).first().waitFor() })
  await step('edit profile', async () => { await signIn(); await page.goto(`${LIVE}/account`); await page.getByRole('button', { name: 'Sửa hồ sơ' }).click(); await page.getByRole('heading', { level: 1, name: 'Chỉnh sửa hồ sơ' }).waitFor() })
  // Landlord.
  mock.roles = ['landlord']
  await step('landlord dashboard', async () => { await signIn(); await page.goto(`${LIVE}/landlord`); await page.getByRole('heading', { level: 1 }).first().waitFor() })
  await step('landlord rooms', async () => { await signIn(); await page.goto(`${LIVE}/landlord/rooms`); await page.getByRole('heading', { level: 1 }).first().waitFor() })
  await step('landlord listing form', async () => { await signIn(); await page.goto(`${LIVE}/landlord/create-listing`); await page.getByRole('heading', { level: 1 }).first().waitFor() })
  await step('account landlord', async () => { await signIn(); await page.goto(`${LIVE}/account`); await page.getByRole('heading', { level: 1 }).first().waitFor() })

  if (globalThis.AUDIT_STRICT && findings.length) throw new Error(`final-audit: ${findings[0]}`)
  return { screens, count: findings.length, findings }
}
