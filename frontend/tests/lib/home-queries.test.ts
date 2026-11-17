// Tenant Home -> SafeRoom: the search box and the quick categories only produce filters that GET /api/v1/rooms really supports
// (backend RoomFilters: province and district are exact matches, rent/area are ranges; there is no free-text search).
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { HOME_CATEGORIES, HOME_ROOM_LIMIT, describeFilters, homeSearchFilters } from '../../src/features/safe-room/homeQueries.ts'

test('search text becomes the province filter; an empty search applies no filter', () => {
  assert.deepEqual(homeSearchFilters('  Đà Nẵng '), { province: 'Đà Nẵng' })
  assert.deepEqual(homeSearchFilters('Hà   Nội'), { province: 'Hà Nội' }, 'inner spaces are collapsed')
  assert.deepEqual(homeSearchFilters('   '), {})
  assert.deepEqual(homeSearchFilters('x'.repeat(150)), { province: 'x'.repeat(100) }, 'backend limit: 100 characters')
})

test('every quick category is a real rent/area range (or no filter), with an honest label', () => {
  assert.equal(HOME_ROOM_LIMIT, 5)
  assert.deepEqual(HOME_CATEGORIES.map((category) => [category.label, category.filters]), [
    ['Tất cả phòng', {}],
    ['Dưới 2 triệu', { max_rent_vnd: 2_000_000 }],
    ['2 – 4 triệu', { min_rent_vnd: 2_000_000, max_rent_vnd: 4_000_000 }],
    ['Từ 4 triệu', { min_rent_vnd: 4_000_000 }],
    ['Từ 25 m²', { min_area_m2: 25 }],
  ])
  const supported = new Set(['province', 'min_rent_vnd', 'max_rent_vnd', 'min_area_m2', 'max_area_m2'])
  for (const category of HOME_CATEGORIES) for (const key of Object.keys(category.filters)) assert.ok(supported.has(key), `${category.label}: ${key}`)
})

test('describeFilters names every active filter (what SafeRoom shows above the list)', () => {
  const nbsp = (texts: string[]) => texts.map((text) => text.replace(new RegExp(String.fromCharCode(160), 'g'), ' '))
  assert.deepEqual(describeFilters({}), [])
  assert.deepEqual(nbsp(describeFilters({ province: 'Đà Nẵng', min_rent_vnd: 2_000_000, max_rent_vnd: 4_000_000, min_area_m2: 25, max_area_m2: 40 })),
    ['Tỉnh/thành: Đà Nẵng', 'Giá từ 2.000.000 đ', 'Giá đến 4.000.000 đ', 'Diện tích từ 25 m²', 'Diện tích đến 40 m²'])
  assert.deepEqual(nbsp(describeFilters({ max_rent_vnd: 0, province: undefined })), ['Giá đến 0 đ'])
})

test('the real Home never imports the preview fixtures (followed through its local imports)', () => {
  const root = new URL('../../src/', import.meta.url)
  const seen = new Set<string>()
  const visit = (file: URL) => {
    if (seen.has(file.href)) return
    seen.add(file.href)
    const source = readFileSync(file, 'utf8')
    assert.ok(!/roomFixtures|searchFilters|PreviewHomePage/.test(source), `${file.pathname} reaches preview data`)
    for (const match of source.matchAll(/from '(\.{1,2}\/[^']+)'/g)) {
      if (/\.(css|svg|png)$/.test(match[1])) continue
      for (const extension of ['', '.ts', '.tsx']) {
        try { const next = new URL(match[1] + extension, file); readFileSync(next); visit(next); break } catch { /* try the next extension */ }
      }
    }
  }
  visit(new URL('features/safe-room/LiveHome.tsx', root))
  assert.ok(seen.size > 5, 'the import walk found the modules')
})
