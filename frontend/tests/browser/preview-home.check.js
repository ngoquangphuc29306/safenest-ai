// Browser check that the signed-out DEVELOPMENT PREVIEW still has its fixture Home, search flow and room page after the real
// tenant Home/room page were added (MS-2), and that the two never mix. Not part of `node --test`. The rooms API is mocked.
//   VITE_ENABLE_FRONTEND_PREVIEW=true VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5179 --strictPort
//   playwright-cli open --browser=chrome && playwright-cli run-code --filename=tests/browser/preview-home.check.js
async page => {
  const PREVIEW = globalThis.PREVIEW_URL || 'http://localhost:5179'
  const API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`preview-home: ${message}`) }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' }
  const realRoom = { listing_id: '00000000-0000-4000-8000-000000000001', title: 'Phòng thật từ API', description: 'x', province: 'Đà Nẵng', district: null, rent_vnd: 2000000, deposit_vnd: null,
    area_m2: '20.00', availability: 'available', available_from: null, amenities: [], published_at: '2026-11-05T03:00:00Z', images: [], costs: [] }
  const apiCalls = []
  await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${API}/**`, (route) => {
    const path = new URL(route.request().url()).pathname
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    apiCalls.push(path)
    return route.fulfill({ status: path === '/api/v1/rooms' ? 200 : 404, headers: cors, contentType: 'application/json', body: JSON.stringify(path === '/api/v1/rooms' ? { items: [realRoom], limit: 20, offset: 0, has_more: false } : { error: { code: 'RESOURCE_NOT_ACCESSIBLE', message: 'x' } }) })
  })
  const waitPath = (path) => page.waitForFunction((expected) => location.pathname === expected, path)
  await page.setViewportSize({ width: 390, height: 780 })
  await page.goto(`${PREVIEW}/`)
  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear() })

  // Fixture Home: labelled as sample data; the real Home's section is not there and the rooms API is not asked for it.
  await page.goto(`${PREVIEW}/home`)
  await page.getByRole('heading', { level: 2, name: 'Phòng trọ nổi bật' }).waitFor()
  const home = await page.locator('main').innerText()
  expect(home.includes('Dữ liệu minh họa') && home.includes('Gần tôi') && !home.includes('Phòng trọ mới đăng') && !home.includes('Phòng thật từ API'), 'the preview Home is not the fixture Home')
  expect(apiCalls.length === 0, `the preview Home called the API: ${apiCalls.join(', ')}`)
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0, 'preview Home overflows')

  // A fixture card opens the fixture room page (never the real one); back returns to Home.
  await page.locator('.home-room-card__open').first().click()
  await waitPath('/rooms/figma-room-one')
  await page.getByRole('heading', { level: 1, name: 'Chi tiết phòng trọ' }).waitFor()
  const detail = await page.locator('main').innerText()
  expect(detail.includes('Dữ liệu mẫu trong Frontend Preview') && await page.locator('.live-room').count() === 0, 'the preview room page is not the fixture page')
  expect(!apiCalls.some((path) => path.startsWith('/api/v1/rooms/')), 'the fixture room page called the room API')
  await page.getByRole('button', { name: 'Quay lại trang chủ' }).click()
  await waitPath('/home')

  // The fixture search flow and its filter sheet still open.
  await page.getByRole('button', { name: 'Mở bộ lọc tìm kiếm' }).click()
  await page.getByRole('button', { name: 'Đóng bộ lọc tìm kiếm' }).first().waitFor()
  await page.keyboard.press('Escape')
  await page.goto(`${PREVIEW}/search/results`)
  await waitPath('/search/results')
  expect(await page.locator('.home-room-card').count() > 0, 'fixture search results are empty')

  // Preview SafeRoom shows API rooms but its cards are not links to the real room page (that needs a real session).
  await page.goto(`${PREVIEW}/home`)
  await page.getByRole('navigation', { name: 'Điều hướng chính' }).getByRole('button', { name: 'SafeRoom' }).click()
  await waitPath('/safe-room')
  await page.locator('.room-card:not(.room-card--skeleton)').first().waitFor()
  expect(await page.locator('.room-card a').count() === 0, 'preview SafeRoom cards link to the real room page')
  expect(await page.getByRole('navigation', { name: 'Điều hướng chính' }).getByRole('button', { name: 'Trang chủ' }).isEnabled(), '"Trang chủ" is disabled in the preview')
  return { ok: true, apiCalls }
}
