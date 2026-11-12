// Browser regression check: on the auth screens (Login, Register, Forgot password) the SafeNest logo is centred on the VIEWPORT (its
// visible artwork, not an oversized image box), sits in the same place on every screen, keeps clear of the back button, which stays
// at the left gutter, and never scrolls sideways. 320/375/390/430 px and 200% zoom (160-215 CSS px). Every request is mocked.
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5182 --strictPort
//   playwright-cli open --browser=chrome && playwright-cli run-code --filename=tests/browser/auth-logo.check.js
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5182'
  const failures = []
  const measure = () => page.evaluate(() => {
    const logo = document.querySelector('.small-brand-logo')
    const parts = [...logo.querySelectorAll('img, .small-brand-logo__word > span')].map((e) => e.getBoundingClientRect())
    const ink = { left: Math.min(...parts.map((r) => r.left)), right: Math.max(...parts.map((r) => r.right)) }
    const box = logo.getBoundingClientRect()
    const back = document.querySelector('[class$="__back"]').getBoundingClientRect()
    const vw = document.documentElement.clientWidth
    return { ink, box: { left: box.left, top: box.top + scrollY, width: box.width, height: box.height }, back: { left: back.left, right: back.right, top: back.top + scrollY, bottom: back.bottom + scrollY }, vw, scrollW: document.documentElement.scrollWidth }
  })
  const near = (a, b, tol = 0.75) => Math.abs(a - b) <= tol
  let reference = null
  for (const [w, h] of [[320, 700], [375, 812], [390, 844], [430, 932], [215, 600], [195, 600], [188, 600], [160, 600]]) {
    await page.setViewportSize({ width: w, height: h })
    await page.goto(`${LIVE}/`); await page.evaluate(() => localStorage.clear()); await page.goto(`${LIVE}/`)
    await page.getByRole('button', { name: /Đăng nhập/ }).first().click()
    const screens = {}
    await page.getByRole('heading', { name: 'Đăng nhập' }).waitFor(); screens.login = await measure()
    await page.getByRole('button', { name: 'Quên mật khẩu?' }).click()
    await page.getByRole('button', { name: 'Quay lại đăng nhập' }).waitFor(); screens.forgot = await measure()
    await page.getByRole('button', { name: 'Quay lại đăng nhập' }).click()
    await page.getByRole('button', { name: 'Đăng ký ngay' }).click()
    await page.getByRole('heading', { name: /Tạo tài khoản/ }).first().waitFor(); screens.register = await measure()
    reference = screens.login
    for (const [name, m] of Object.entries(screens)) {
      const tag = `${name} @${w}px`
      const centre = (m.ink.left + m.ink.right) / 2
      if (!near(centre, m.vw / 2)) failures.push(`${tag}: logo artwork centre ${centre.toFixed(1)} is not the viewport centre ${m.vw / 2}`)
      if (m.ink.left < -0.5 || m.ink.right > m.vw + 0.5) failures.push(`${tag}: logo artwork leaves the viewport (${m.ink.left.toFixed(1)}..${m.ink.right.toFixed(1)} of ${m.vw})`)
      if (m.scrollW > m.vw) failures.push(`${tag}: page scrolls sideways (${m.scrollW} > ${m.vw})`)
      const sameRow = m.back.top < m.box.top + m.box.height && m.back.bottom > m.box.top
      if (sameRow && m.back.right > m.ink.left + 0.5) failures.push(`${tag}: back button overlaps the logo artwork`)
      if (!near(m.back.left, reference.back.left) || !near(m.back.top, reference.back.top)) failures.push(`${tag}: back button moved (${m.back.left.toFixed(1)},${m.back.top.toFixed(1)} vs login ${reference.back.left.toFixed(1)},${reference.back.top.toFixed(1)})`)
      for (const key of ['left', 'top', 'width', 'height']) {
        if (!near(m.box[key], reference.box[key])) failures.push(`${tag}: logo ${key} ${m.box[key].toFixed(1)} differs from login ${reference.box[key].toFixed(1)}`)
      }
    }
    if (w >= 320 && w <= 430) {
      const ox = screens.login.back.left
      if (!near(ox, 8, 1.5)) failures.push(`login @${w}px: back button not at the left gutter (left ${ox.toFixed(1)}, expected 8)`)
    }
  }
  return { sizes: 8, failures }
}
