// Pure display rules of the real room detail: nothing is invented, unknown values say so.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../../src/lib/api/client.ts'
import { areaText, availabilityText, costText, dateText, depositText, locationText, rentText } from '../../src/features/safe-room/roomPresentation.ts'
import { describeContactError } from '../../src/features/safe-room/roomErrors.ts'

const cost = (over: object) => ({ cost_type: 'Điện', disclosure_status: 'specified' as const, amount_vnd: 3500, billing_period: 'kWh', notes: null, ...over })
const nbsp = (text: string) => text.replace(new RegExp(String.fromCharCode(160), 'g'), ' ')

test('money: rent per month; an unknown deposit is never shown as 0', () => {
  assert.equal(nbsp(rentText(2_500_000)), '2.500.000 đ / tháng')
  assert.equal(nbsp(depositText(1_000_000)), '1.000.000 đ')
  assert.equal(nbsp(depositText(0)), '0 đ', 'a declared zero deposit is a real value')
  assert.equal(depositText(null), 'Chưa công bố')
})

test('area, location, availability and dates', () => {
  assert.equal(areaText('25.50'), '25.5 m²')
  assert.equal(areaText('20.00'), '20 m²')
  assert.equal(areaText('100'), '100 m²')
  assert.equal(locationText({ district: 'Hải Châu', province: 'Đà Nẵng' }), 'Hải Châu, Đà Nẵng')
  assert.equal(locationText({ district: null, province: 'Đà Nẵng' }), 'Đà Nẵng')
  assert.equal(availabilityText('available'), 'Còn phòng')
  assert.equal(availabilityText('Sắp trống'), 'Sắp trống', 'any other value is shown as stored')
  assert.equal(dateText('2026-11-05'), '05/11/2026')
  assert.equal(dateText('2026-11-05T17:30:00Z'), '05/11/2026')
  assert.equal(dateText('soon'), 'soon', 'an unreadable date is shown as received, not guessed')
})

test('costs: specified shows the amount, unknown and not-applicable say so', () => {
  assert.equal(nbsp(costText(cost({}))), '3.500 đ / kWh')
  assert.equal(nbsp(costText(cost({ billing_period: null }))), '3.500 đ')
  assert.equal(costText(cost({ disclosure_status: 'unknown', amount_vnd: null })), 'Chưa công bố')
  assert.equal(costText(cost({ disclosure_status: 'not_applicable', amount_vnd: null })), 'Không áp dụng')
  assert.equal(costText(cost({ amount_vnd: null })), 'Chưa công bố', 'a specified cost without an amount is not shown as 0')
})

test('contact errors: one safe text per refusal, with the wait from Retry-After', () => {
  const http = (status: number, retryAfterSeconds: number | null = null) => new ApiError({ kind: 'http', status, code: `HTTP_${status}`, retryAfterSeconds })
  assert.equal(describeContactError(http(401)), 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.')
  assert.equal(describeContactError(http(404)), 'Chủ trọ chưa chia sẻ số điện thoại hoặc tin không còn công khai.')
  assert.equal(describeContactError(http(429, 45)), 'Bạn đã xem quá nhiều số liên hệ. Thử lại sau 45 giây.')
  assert.equal(describeContactError(http(429, 60)), 'Bạn đã xem quá nhiều số liên hệ. Thử lại sau 1 phút.')
  assert.equal(describeContactError(http(429, 61)), 'Bạn đã xem quá nhiều số liên hệ. Thử lại sau 2 phút.')
  assert.equal(describeContactError(http(429)), 'Bạn đã xem quá nhiều số liên hệ. Thử lại sau ít phút.')
  assert.equal(describeContactError(http(503)), 'Máy chủ tạm thời không khả dụng. Vui lòng thử lại sau ít phút.')
  assert.equal(describeContactError(new ApiError({ kind: 'network', status: 0, code: 'NETWORK_ERROR' })), 'Không kết nối được tới máy chủ. Hãy kiểm tra mạng rồi thử lại.')
  assert.equal(describeContactError(new ApiError({ kind: 'network', status: 0, code: 'REQUEST_TIMEOUT' })), 'Máy chủ phản hồi quá chậm. Vui lòng thử lại.')
  assert.equal(describeContactError(http(403)), 'Đã xảy ra lỗi. Vui lòng thử lại sau.')
})
