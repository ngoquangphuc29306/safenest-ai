// Browser check for GAP-01 (delete a contract from the live History screen). Not part of `node --test`.
// MOCKED: Supabase auth and every API request are answered in the browser by an in-memory fake (25 synthetic contracts,
// DELETE per case). It is NOT evidence about the real backend; nothing leaves the mocked origins. The preview is OFF.
// Targets http://localhost:5191 by default (globalThis.LIVE_URL is only a fallback override; playwright-cli does not keep it between
// run-code calls). Start the dev server (placeholder public values) on that port, then run in Chromium and WebKit:
//   VITE_ENABLE_FRONTEND_PREVIEW=false VITE_SUPABASE_URL=http://sbmock.localhost:54321 VITE_SUPABASE_ANON_KEY=sb_publishable_mock \
//     VITE_API_BASE_URL=http://apimock.localhost:8000 npx vite --port 5191 --strictPort
//   playwright-cli -s=gap01 open --browser=chrome   (or --browser=webkit)
//   playwright-cli -s=gap01 run-code --filename=tests/browser/contract-deletion.check.js
async page => {
  const LIVE = globalThis.LIVE_URL || 'http://localhost:5191'
  const SB = 'http://sbmock.localhost:54321', API = 'http://apimock.localhost:8000'
  const expect = (ok, message) => { if (!ok) throw new Error(`contract-deletion: ${message}`) }
  const now = Math.floor(Date.now() / 1000)
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'nguoi.thue@example.invalid', user_metadata: {}, app_metadata: {}, created_at: '2026-01-01T00:00:00Z' }
  const session = { access_token: 'mock.token.value', token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: 'mock-refresh', user }
  const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*', 'access-control-expose-headers': '*' }
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
  const ACCEPTED = 'Đã nhận yêu cầu xóa. Hợp đồng và báo cáo không còn truy cập được; dữ liệu đang được xóa khỏi hệ thống.'
  const UNAVAILABLE = 'Dịch vụ tạm thời không khả dụng. Vui lòng thử lại sau.'

  // ---- in-memory fake backend ---------------------------------------------------------------------------------------
  const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
  const fileName = (n) => `hop-dong-${String(n).padStart(2, '0')}.pdf`
  const makeContract = (n) => ({ contract_id: id(n), original_filename: fileName(n), size_bytes: 120000 + n, created_at: `2026-11-${String(30 - n).padStart(2, '0')}T03:00:00Z` })
  const fake = { contracts: [], mode: 'ok', deleteDelay: 0, moreDelay: 0, calls: [], lists: [], deletes: [], dialogs: [], accept: true }
  const reset = () => Object.assign(fake, { contracts: Array.from({ length: 25 }, (_u, i) => makeContract(i + 1)), mode: 'ok', deleteDelay: 0, moreDelay: 0, calls: [], lists: [], deletes: [], dialogs: [], accept: true })
  const respond = (route, status, body) => route.fulfill({ status, headers: cors, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {})

  // The CLI's own page holds dialogs as modal state; a dedicated page lets this check answer window.confirm itself.
  const cliPage = page
  page = await cliPage.context().newPage()
  const hosts = new Set()
  const onRequest = (request) => { const url = request.url(); if (/^https?:/.test(url)) hosts.add(new URL(url).host) }
  const onDialog = (dialog) => { fake.dialogs.push(dialog.message()); return fake.accept ? dialog.accept() : dialog.dismiss() }
  page.on('request', onRequest)
  page.on('dialog', onDialog)
  await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {})
  await page.context().route(`${SB}/**`, (route) => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (route.request().url().includes('/logout')) return route.fulfill({ status: 204, headers: cors })
    return route.fulfill({ status: 200, headers: cors, contentType: 'application/json', body: JSON.stringify(route.request().url().includes('/user') ? user : session) })
  })
  await page.context().route(`${API}/**`, async (route) => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname, method = req.method()
    if (method === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    fake.calls.push(`${method} ${path}`)
    if (path === '/api/v1/me') return respond(route, 200, { user_id: user.id, full_name: 'Người Thuê', phone: null, phone_sharing_consent_at: null, roles: ['tenant'] })
    if (path === '/api/v1/contracts' && method === 'GET') {
      const limit = Number(url.searchParams.get('limit')), offset = Number(url.searchParams.get('offset'))
      fake.lists.push({ offset, at: fake.calls.length })
      if (offset > 0 && fake.moreDelay) await wait(fake.moreDelay)
      return respond(route, 200, { items: fake.contracts.slice(offset, offset + limit), limit, offset, has_more: offset + limit < fake.contracts.length })
    }
    const match = path.match(/^\/api\/v1\/contracts\/([0-9a-f-]{36})(\/reviews)?$/)
    if (match && match[2] && method === 'GET') return respond(route, 200, { items: [], limit: 1, offset: 0, has_more: false })
    if (match && !match[2] && method === 'DELETE') {
      fake.deletes.push({ id: match[1], auth: req.headers()['authorization'], at: fake.calls.length })
      if (fake.deleteDelay) await wait(fake.deleteDelay)
      if (fake.mode === '500') return respond(route, 503, { error: { code: 'DEPENDENCY_UNAVAILABLE', message: 'SECRET server text', request_id: 'r' } })
      fake.contracts = fake.contracts.filter((contract) => contract.contract_id !== match[1])
      if (fake.mode === '404') return respond(route, 404, { error: { code: 'RESOURCE_NOT_ACCESSIBLE', message: 'SECRET server text', request_id: 'r' } })
      return respond(route, 202, { deletion_request_id: '00000000-0000-4000-8000-0000000000dd', status_url: '/api/v1/deletion-requests/00000000-0000-4000-8000-0000000000dd' })
    }
    return respond(route, 404, { error: { code: 'RESOURCE_NOT_ACCESSIBLE', message: 'x', request_id: 'r' } })
  })

  // ---- helpers ------------------------------------------------------------------------------------------------------
  const card = (n) => page.locator('.saved-contract-card').filter({ has: page.getByRole('heading', { name: fileName(n), exact: true }) })
  const deleteButton = (n) => card(n).getByRole('button', { name: /^(Xóa hợp đồng|Đang gửi yêu cầu xóa…)$/ })
  const cards = (n) => page.waitForFunction((expected) => document.querySelectorAll('.saved-contract-card').length === expected, n)
  const more = () => page.getByRole('button', { name: /^(Tải thêm|Đang tải…)$/ })
  const open = async () => {
    await page.goto(`${LIVE}/`)
    await page.evaluate((value) => { localStorage.clear(); localStorage.setItem('sb-sbmock-auth-token', JSON.stringify(value)) }, session)
    await page.goto(`${LIVE}/contracts`)
    await cards(20)
  }
  const fresh = async () => { reset(); await open() }
  const ariaDisabled = async (locator) => (await locator.getAttribute('aria-disabled')) === 'true'
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  const results = []
  const done = (name) => results.push(name)

  try {
    await page.setViewportSize({ width: 375, height: 780 })

    // delete-accepted
    await fresh()
    expect(await page.locator('.saved-contract-card').getByRole('button', { name: 'Xóa hợp đồng' }).count() === 20, 'no delete button on every live card')
    await deleteButton(3).click()
    await cards(19)
    expect(fake.dialogs.length === 1 && fake.dialogs[0].includes(fileName(3)) && fake.dialogs[0].startsWith('Xóa “'), `dialog text: ${fake.dialogs}`)
    expect(fake.deletes.length === 1 && fake.deletes[0].id === id(3) && fake.deletes[0].auth === 'Bearer mock.token.value', `DELETE ${JSON.stringify(fake.deletes)}`)
    expect(await card(3).count() === 0, 'deleted card still shown')
    await page.getByRole('status').filter({ hasText: ACCEPTED }).waitFor({ timeout: 5000 })
    await page.reload()
    await cards(20)
    expect(await card(3).count() === 0, 'deleted card is back after reload')
    done('delete-accepted')

    // delete-dismissed
    await fresh()
    fake.accept = false
    await deleteButton(2).click()
    await wait(300)
    expect(fake.dialogs.length === 1 && fake.deletes.length === 0 && await card(2).count() === 1, 'dismissed dialog sent a DELETE or removed the card')
    done('delete-dismissed')

    // delete-404: looks like success, list re-read from offset 0
    await fresh()
    fake.mode = '404'
    const listsBefore = fake.lists.length
    await deleteButton(4).click()
    await page.getByRole('status').filter({ hasText: ACCEPTED }).waitFor({ timeout: 5000 })
    await cards(20) // 24 left on the server, first page of 20 again
    expect(await card(4).count() === 0 && await page.locator('.saved-contracts [role="alert"]').count() === 0, '404 shows the card or an error')
    expect(fake.lists.slice(listsBefore).some((list) => list.offset === 0), 'list was not re-fetched from offset 0 after 404')
    done('delete-404')

    // delete-500
    await fresh()
    fake.mode = '500'
    await deleteButton(5).click()
    await card(5).getByRole('alert').filter({ hasText: UNAVAILABLE }).waitFor({ timeout: 5000 })
    const shown = await page.locator('main').innerText()
    expect(!shown.includes('SECRET') && await card(5).count() === 1, '500 leaked server text or removed the card')
    expect(!(await ariaDisabled(deleteButton(5))) && (await deleteButton(5).innerText()).includes('Xóa hợp đồng'), 'button not usable again after 500')
    fake.mode = 'ok'
    await deleteButton(5).click() // a new attempt clears the error and succeeds
    await cards(19)
    expect(await page.locator('.saved-contracts [role="alert"]').count() === 0, 'error stayed after a successful retry')
    done('delete-500')

    // delete-double-tap: one request
    await fresh()
    fake.deleteDelay = 800
    await deleteButton(6).dblclick()
    await cards(19)
    expect(fake.deletes.length === 1 && fake.dialogs.length === 1, `double tap: ${fake.deletes.length} DELETE, ${fake.dialogs.length} dialogs`)
    done('delete-double-tap')

    // delete-then-load-more: offset 19, 24 distinct cards
    await fresh()
    await deleteButton(3).click()
    await cards(19)
    await more().click()
    await cards(24)
    expect(fake.lists[fake.lists.length - 1].offset === 19, `load-more offset ${fake.lists[fake.lists.length - 1].offset}`)
    const names = await page.locator('.saved-contract-card h2').allInnerTexts()
    expect(new Set(names).size === 24 && !names.includes(fileName(3)), `cards after load-more: ${names.length} (${new Set(names).size} distinct)`)
    for (let n = 1; n <= 25; n += 1) expect(n === 3 || names.includes(fileName(n)), `contract ${n} is missing`)
    done('delete-then-load-more')

    // delete-during-load-more: delete buttons inert while the page is pending
    await fresh()
    fake.moreDelay = 1500
    await more().click()
    await page.getByRole('button', { name: 'Đang tải…' }).waitFor()
    for (const n of [1, 7]) expect(await ariaDisabled(deleteButton(n)), `delete button ${n} is not aria-disabled while loading more`)
    await deleteButton(7).evaluate((el) => el.click()) // immediate, so the click lands while the page is still pending
    await wait(200)
    expect(fake.dialogs.length === 0 && fake.deletes.length === 0, `a delete started while pending: dialogs=${JSON.stringify(fake.dialogs)} deletes=${JSON.stringify(fake.deletes)} aria=${await deleteButton(7).getAttribute('aria-disabled')}`)
    await cards(25)
    expect(!(await ariaDisabled(deleteButton(7))), 'delete button stayed disabled after the page arrived')
    await deleteButton(7).click()
    await cards(24)
    expect(fake.deletes.length === 1, 'delete did not work after the page arrived')
    done('delete-during-load-more')

    // load-more-during-delete: "Tải thêm" inert while a delete is pending
    await fresh()
    fake.deleteDelay = 1500
    await deleteButton(3).click()
    await page.getByRole('button', { name: 'Đang gửi yêu cầu xóa…' }).waitFor()
    expect(await ariaDisabled(more()) && await ariaDisabled(deleteButton(3)), '"Tải thêm" or the pending delete button is not aria-disabled')
    const listsDuring = fake.lists.length
    await more().evaluate((el) => el.click())
    await wait(200)
    expect(fake.lists.length === listsDuring, '"Tải thêm" sent a list request while a delete was pending')
    await cards(19)
    await page.getByRole('status').filter({ hasText: ACCEPTED }).waitFor({ timeout: 5000 })
    expect(!(await ariaDisabled(more())), '"Tải thêm" stayed disabled after the delete finished')
    await more().click()
    await cards(24)
    expect(fake.lists[fake.lists.length - 1].offset === 19, `offset after delete ${fake.lists[fake.lists.length - 1].offset}`)
    done('load-more-during-delete')

    // keyboard: Tab reaches the button, Enter opens the dialog
    await fresh()
    fake.accept = false
    let reached = false
    for (let i = 0; i < 20 && !reached; i += 1) {
      await page.keyboard.press('Tab')
      reached = await page.evaluate((name) => document.activeElement?.textContent?.trim() === 'Xóa hợp đồng' && document.activeElement.closest('article')?.querySelector('h2')?.textContent === name, fileName(1))
    }
    expect(reached, 'Tab never reached the first delete button')
    await page.keyboard.press('Enter')
    await wait(300)
    expect(fake.dialogs.length === 1 && fake.deletes.length === 0, `Enter: ${fake.dialogs.length} dialogs`)
    await page.keyboard.press('Space')
    await wait(300)
    expect(fake.dialogs.length === 2 && fake.deletes.length === 0, `Space: ${fake.dialogs.length} dialogs`)
    done('keyboard')

    // widths: no sideways scroll, touch target >= 44px (also while a notice and an error are shown)
    for (const width of [375, 1280]) {
      await page.setViewportSize({ width, height: 780 })
      await fresh()
      fake.mode = '500'
      await deleteButton(1).click()
      await card(1).getByRole('alert').waitFor()
      fake.mode = 'ok'
      await deleteButton(2).click()
      await page.getByRole('status').filter({ hasText: ACCEPTED }).waitFor({ timeout: 5000 })
      expect(await overflow() <= 0, `${width}px: page scrolls sideways by ${await overflow()}px`)
      const box = await deleteButton(1).boundingBox()
      expect(box && box.width >= 44 && box.height >= 44, `${width}px: delete button ${JSON.stringify(box)}`)
      done(`width-${width}`)
    }

    const allowed = new Set([new URL(LIVE).host, new URL(SB).host, new URL(API).host])
    expect([...hosts].every((host) => allowed.has(host)), `requests left the mocked origins: ${[...hosts].join(', ')}`)
  } finally {
    page.off('request', onRequest)
    page.off('dialog', onDialog)
    await page.close().catch(() => {})
  }
  return { results, note: 'MOCKED in-memory backend; not real backend evidence' }
}
