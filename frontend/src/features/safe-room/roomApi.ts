// Tenant marketplace reads (backend: endpoints/rooms.py, listing_media.py, contacts.py):
//   GET /api/v1/rooms                         -> RoomPage   (public, anonymous)
//   GET /api/v1/rooms/{id}                    -> Room       (public; 404 when not public)
//   GET /api/v1/rooms/{id}/images             -> image list (public; 503 FEATURE_NOT_ENABLED when media is off)
//   GET /api/v1/rooms/{id}/contact            -> phone      (Bearer token; 404 / 429 + Retry-After)
// Every response is validated; an unexpected shape is an `invalid_response` ApiError, never guessed data.
import { ApiError, api } from '../../lib/api/client.ts'
import type { PublicImageItem, PublicRoom, PublicRoomCost, PublicRoomImage, RoomContact, RoomFilters, RoomPage, RoomSort } from './types'

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const PHONE = /^\+?[0-9]{8,15}$/
const DISCLOSURES: readonly string[] = ['specified', 'unknown', 'not_applicable']

/** The only ids that may be placed in a request path. */
export const isListingId = (value: unknown): value is string => typeof value === 'string' && UUID.test(value)

const invalidResponse = () => new ApiError({ kind: 'invalid_response', status: 200, code: 'INVALID_RESPONSE' })
const notFound = () => new ApiError({ kind: 'http', status: 404, code: 'RESOURCE_NOT_ACCESSIBLE' })

function record(value: unknown): Record<string, unknown> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) throw invalidResponse()
  return value as Record<string, unknown>
}
function text(value: unknown): string {
  if (typeof value !== 'string') throw invalidResponse()
  return value
}
function nullableText(value: unknown): string | null {
  return value === null || value === undefined ? null : text(value)
}
function money(value: unknown): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) throw invalidResponse()
  return value
}
function list<T>(value: unknown, item: (entry: unknown) => T): T[] {
  if (!Array.isArray(value)) throw invalidResponse()
  return value.map(item)
}
function sameId(value: unknown, expected: string): string {
  if (!isListingId(value) || value.toLowerCase() !== expected.toLowerCase()) throw invalidResponse()
  return value
}

function parseImageMeta(value: unknown): PublicRoomImage {
  const image = record(value)
  return { display_order: money(image.display_order), alt_text: nullableText(image.alt_text) }
}

function parseCost(value: unknown): PublicRoomCost {
  const cost = record(value)
  const status = text(cost.disclosure_status)
  if (!DISCLOSURES.includes(status)) throw invalidResponse()
  return {
    cost_type: text(cost.cost_type), disclosure_status: status as PublicRoomCost['disclosure_status'],
    amount_vnd: cost.amount_vnd === null || cost.amount_vnd === undefined ? null : money(cost.amount_vnd),
    billing_period: nullableText(cost.billing_period), notes: nullableText(cost.notes),
  }
}

export function parseRoom(value: unknown): PublicRoom {
  const room = record(value)
  if (!isListingId(room.listing_id)) throw invalidResponse()
  if (!/^\d+(\.\d+)?$/.test(text(room.area_m2))) throw invalidResponse()
  return {
    listing_id: room.listing_id, title: text(room.title), description: text(room.description), province: text(room.province),
    district: nullableText(room.district), rent_vnd: money(room.rent_vnd),
    deposit_vnd: room.deposit_vnd === null || room.deposit_vnd === undefined ? null : money(room.deposit_vnd),
    area_m2: text(room.area_m2), availability: text(room.availability), available_from: nullableText(room.available_from),
    amenities: list(room.amenities, text), published_at: text(room.published_at),
    images: list(room.images, parseImageMeta), costs: list(room.costs, parseCost),
  }
}

export function parseRoomPage(value: unknown): RoomPage {
  const page = record(value)
  if (typeof page.has_more !== 'boolean') throw invalidResponse()
  // `limit` and `offset` only echo the request and are not used, so they are not read.
  return { items: list(page.items, parseRoom), has_more: page.has_more }
}

export function parseRoomImages(value: unknown, listingId: string): PublicImageItem[] {
  const page = record(value)
  sameId(page.listing_id, listingId)
  return list(page.items, (entry) => {
    const image = record(entry)
    if (!isListingId(image.image_id)) throw invalidResponse()
    return { image_id: image.image_id, display_order: money(image.display_order), alt_text: nullableText(image.alt_text), content_url: text(image.content_url) }
  })
}

export function parseRoomContact(value: unknown, listingId: string): RoomContact {
  const contact = record(value)
  const phone = text(contact.phone)
  if (!PHONE.test(phone)) throw invalidResponse() // the value ends up in a `tel:` link
  return { listing_id: sameId(contact.listing_id, listingId), phone }
}

/** One page of public rooms. Anonymous: no token is passed, so no Authorization header is sent. */
export async function fetchRoomPage(sort: RoomSort, filters: RoomFilters, offset: number, limit: number, signal: AbortSignal): Promise<RoomPage> {
  return parseRoomPage((await api.get('/api/v1/rooms', { query: { limit, offset, sort, ...filters }, signal })).data)
}

export async function fetchRoom(listingId: string, signal: AbortSignal): Promise<PublicRoom> {
  if (!isListingId(listingId)) throw notFound()
  const room = parseRoom((await api.get(`/api/v1/rooms/${listingId}`, { signal })).data)
  sameId(room.listing_id, listingId)
  return room
}

export async function fetchRoomImages(listingId: string, signal: AbortSignal): Promise<PublicImageItem[]> {
  if (!isListingId(listingId)) throw notFound()
  return parseRoomImages((await api.get(`/api/v1/rooms/${listingId}/images`, { signal })).data, listingId)
}

/** The landlord's phone for one public listing. Called only on the person's explicit request; the result is never stored here. */
export async function fetchRoomContact(listingId: string, getToken: () => Promise<string | null>, signal: AbortSignal): Promise<RoomContact> {
  if (!isListingId(listingId)) throw notFound()
  const token = await getToken()
  // No token means no request: the caller gets the same structured 401 the backend would have produced.
  if (!token) throw new ApiError({ kind: 'http', status: 401, code: 'AUTHENTICATION_REQUIRED' })
  return parseRoomContact((await api.get(`/api/v1/rooms/${listingId}/contact`, { token, signal })).data, listingId)
}
