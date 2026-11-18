// Landlord listing endpoints (docs/api/API_CONTRACT.md §4 and the "owner media reload" addendum). All need a Bearer token and the
// `landlord` role; the owner always comes from the token, so nothing here ever sends an owner or a role.
//   GET   /api/v1/landlord/listings?limit&offset                          -> ListingPage
//   POST  /api/v1/landlord/listings                                       -> ManagedListing (201)
//   GET   /api/v1/landlord/listings/{id}                                  -> ManagedListing
//   PATCH /api/v1/landlord/listings/{id}/versions/{version_id}            -> ManagedListing (draft versions only)
//   POST  /api/v1/landlord/listings/{id}/versions                         -> ManagedListing (new draft, 201)
//   POST  /api/v1/landlord/listings/{id}/versions/{version_id}/submit     -> ManagedListing (pending_review)
//   GET/POST /api/v1/landlord/listings/{id}/media, GET .../media/{media_id}/content (feature-flagged: 503 FEATURE_NOT_ENABLED)
//
// Note: relative imports in `src/lib` carry the `.ts` extension so `frontend/tests` can run them with `node --test`.
import { ApiError, api as defaultClient, type ApiClient } from './client.ts'

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export type VersionStatus = 'draft' | 'pending_review' | 'approved' | 'rejected' | 'withdrawn'
const STATUSES: readonly string[] = ['draft', 'pending_review', 'approved', 'rejected', 'withdrawn']

export interface ListingSummary {
  id: string
  landlord_visibility: 'visible' | 'hidden'
  current_public_version_id: string | null
  admin_blocked: boolean
  created_at: string
  title: string | null
  latest_version_status: VersionStatus | null
}
export interface ListingPageResult { items: ListingSummary[]; hasMore: boolean }

export interface ListingCost { cost_type: string; disclosure_status: 'specified' | 'unknown' | 'not_applicable'; amount_vnd: number | null; billing_period: string | null; notes: string | null }
export interface ManagedImage { id: string; media_id: string | null; display_order: number; alt_text: string | null }
export interface ManagedVersion {
  id: string
  version_number: number
  status: VersionStatus
  title: string
  description: string
  address_line: string
  province: string
  district: string | null
  ward: string | null
  /** Decimal strings; this app never edits them, it only carries them into a new draft version. */
  latitude: string | null
  longitude: string | null
  rent_vnd: number
  deposit_vnd: number | null
  /** Decimal string as the backend serialises it ("25.00"). */
  area_m2: string
  availability: string
  available_from: string | null
  amenities: string[]
  rejection_reason: string | null
  images: ManagedImage[]
  /** Read only: this app never edits costs, it only carries them into a new draft version so they are not lost. */
  costs: ListingCost[]
}
export interface ManagedListing {
  id: string
  landlord_visibility: 'visible' | 'hidden'
  current_public_version_id: string | null
  admin_blocked: boolean
  created_at: string
  /** Newest first. */
  versions: ManagedVersion[]
  versions_has_more: boolean
}

export interface UploadedFile {
  file_id: string
  original_filename: string
  detected_content_type: 'image/jpeg' | 'image/png'
  size_bytes: number
  upload_status: 'ready'
  created_at: string
}
export interface OwnerMediaPageResult { listing_id: string; items: UploadedFile[]; hasMore: boolean }

export interface ImageAttachment { media_id: string; display_order: number; alt_text: string | null }
/** Request body of POST listing / POST version. Costs are sent only to carry an existing version's costs into a new version. */
export interface ListingDraftBody {
  title: string
  description?: string
  address_line: string
  province: string
  district?: string | null
  ward?: string | null
  latitude?: string | null
  longitude?: string | null
  rent_vnd: number
  deposit_vnd?: number | null
  area_m2: string
  availability: string
  available_from?: string | null
  amenities?: string[]
  images?: ImageAttachment[]
  costs?: ListingCost[]
}
/** Request body of PATCH version: only the fields that are sent change. */
export type ListingPatchBody = Partial<ListingDraftBody>

function invalid(): ApiError {
  return new ApiError({ kind: 'invalid_response', status: 200, code: 'INVALID_RESPONSE' })
}
function record(value: unknown): Record<string, unknown> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) throw invalid()
  return value as Record<string, unknown>
}
const uuid = (v: unknown): string => { if (typeof v !== 'string' || !UUID.test(v)) throw invalid(); return v }
const nullableUuid = (v: unknown): string | null => (v === null || v === undefined ? null : uuid(v))
const text = (v: unknown): string => { if (typeof v !== 'string') throw invalid(); return v }
const nullableText = (v: unknown): string | null => (v === null || v === undefined ? null : text(v))
const bool = (v: unknown): boolean => { if (typeof v !== 'boolean') throw invalid(); return v }
const int = (v: unknown): number => { if (typeof v !== 'number' || !Number.isSafeInteger(v)) throw invalid(); return v }
const nullableInt = (v: unknown): number | null => (v === null || v === undefined ? null : int(v))
const status = (v: unknown): VersionStatus => { if (typeof v !== 'string' || !STATUSES.includes(v)) throw invalid(); return v as VersionStatus }
const visibility = (v: unknown): 'visible' | 'hidden' => { if (v !== 'visible' && v !== 'hidden') throw invalid(); return v }
function decimalText(v: unknown): string {
  if (typeof v === 'number' && Number.isFinite(v)) return String(v)
  if (typeof v === 'string' && /^\d+(\.\d+)?$/.test(v)) return v
  throw invalid()
}
function nullableCoordinate(v: unknown): string | null {
  if (v === null || v === undefined) return null
  if (typeof v === 'number' && Number.isFinite(v)) return String(v)
  if (typeof v === 'string' && /^-?\d+(\.\d+)?$/.test(v)) return v
  throw invalid()
}
function array(v: unknown): unknown[] { if (!Array.isArray(v)) throw invalid(); return v }

function parseImage(raw: unknown): ManagedImage {
  const r = record(raw)
  return { id: uuid(r.id), media_id: nullableUuid(r.media_id), display_order: int(r.display_order), alt_text: nullableText(r.alt_text) }
}

function parseCost(raw: unknown): ListingCost {
  const r = record(raw)
  if (r.disclosure_status !== 'specified' && r.disclosure_status !== 'unknown' && r.disclosure_status !== 'not_applicable') throw invalid()
  return { cost_type: text(r.cost_type), disclosure_status: r.disclosure_status, amount_vnd: nullableInt(r.amount_vnd), billing_period: nullableText(r.billing_period), notes: nullableText(r.notes) }
}

export function parseManagedVersion(raw: unknown): ManagedVersion {
  const r = record(raw)
  return {
    id: uuid(r.id), version_number: int(r.version_number), status: status(r.status), title: text(r.title), description: text(r.description),
    address_line: text(r.address_line), province: text(r.province), district: nullableText(r.district), ward: nullableText(r.ward),
    latitude: nullableCoordinate(r.latitude), longitude: nullableCoordinate(r.longitude),
    rent_vnd: int(r.rent_vnd), deposit_vnd: nullableInt(r.deposit_vnd), area_m2: decimalText(r.area_m2), availability: text(r.availability),
    available_from: nullableText(r.available_from), amenities: array(r.amenities).map(text), rejection_reason: nullableText(r.rejection_reason),
    images: array(r.images).map(parseImage), costs: array(r.costs).map(parseCost),
  }
}

export function parseManagedListing(data: unknown): ManagedListing {
  const r = record(data)
  return {
    id: uuid(r.id), landlord_visibility: visibility(r.landlord_visibility), current_public_version_id: nullableUuid(r.current_public_version_id),
    admin_blocked: bool(r.admin_blocked), created_at: text(r.created_at), versions: array(r.versions).map(parseManagedVersion),
    versions_has_more: r.versions_has_more === undefined ? false : bool(r.versions_has_more),
  }
}

export function parseListingPage(data: unknown): ListingPageResult {
  const r = record(data)
  const items = array(r.items).map((raw): ListingSummary => {
    const s = record(raw)
    return {
      id: uuid(s.id), landlord_visibility: visibility(s.landlord_visibility), current_public_version_id: nullableUuid(s.current_public_version_id),
      admin_blocked: bool(s.admin_blocked), created_at: text(s.created_at), title: nullableText(s.title),
      latest_version_status: s.latest_version_status === null || s.latest_version_status === undefined ? null : status(s.latest_version_status),
    }
  })
  return { items, hasMore: bool(r.has_more) }
}

export function parseUploadedFile(data: unknown): UploadedFile {
  const r = record(data)
  if ((r.detected_content_type !== 'image/jpeg' && r.detected_content_type !== 'image/png') || r.upload_status !== 'ready') throw invalid()
  return {
    file_id: uuid(r.file_id), original_filename: text(r.original_filename), detected_content_type: r.detected_content_type,
    size_bytes: int(r.size_bytes), upload_status: 'ready', created_at: text(r.created_at),
  }
}

export function parseOwnerMediaPage(data: unknown): OwnerMediaPageResult {
  const r = record(data)
  return { listing_id: uuid(r.listing_id), items: array(r.items).map(parseUploadedFile), hasMore: bool(r.has_more) }
}

export function createLandlordApi(getToken: () => Promise<string | null>, client: ApiClient = defaultClient) {
  async function token(): Promise<string> {
    const value = await getToken()
    if (!value) throw new ApiError({ kind: 'http', status: 401, code: 'AUTHENTICATION_REQUIRED' })
    return value
  }
  const checked = (...ids: string[]) => { if (!ids.every((id) => UUID.test(id))) throw new TypeError('Invalid id') }
  const base = '/api/v1/landlord/listings'

  return {
    async listListings(limit: number, offset: number, signal?: AbortSignal): Promise<ListingPageResult> {
      return parseListingPage((await client.get(base, { query: { limit, offset }, token: await token(), signal })).data)
    },
    async getListing(listingId: string, signal?: AbortSignal): Promise<ManagedListing> {
      checked(listingId)
      return parseManagedListing((await client.get(`${base}/${listingId}`, { token: await token(), signal })).data)
    },
    async createListing(body: ListingDraftBody, signal?: AbortSignal): Promise<ManagedListing> {
      return parseManagedListing((await client.post(base, { json: body, token: await token(), signal })).data)
    },
    async patchVersion(listingId: string, versionId: string, body: ListingPatchBody, signal?: AbortSignal): Promise<ManagedListing> {
      checked(listingId, versionId)
      return parseManagedListing((await client.patch(`${base}/${listingId}/versions/${versionId}`, { json: body, token: await token(), signal })).data)
    },
    async createVersion(listingId: string, body: ListingDraftBody, signal?: AbortSignal): Promise<ManagedListing> {
      checked(listingId)
      return parseManagedListing((await client.post(`${base}/${listingId}/versions`, { json: body, token: await token(), signal })).data)
    },
    async submitVersion(listingId: string, versionId: string, signal?: AbortSignal): Promise<ManagedListing> {
      checked(listingId, versionId)
      return parseManagedListing((await client.post(`${base}/${listingId}/versions/${versionId}/submit`, { token: await token(), signal })).data)
    },
    async showListing(listingId: string, signal?: AbortSignal): Promise<ManagedListing> {
      checked(listingId)
      return parseManagedListing((await client.post(`${base}/${listingId}/show`, { token: await token(), signal })).data)
    },
    async hideListing(listingId: string, signal?: AbortSignal): Promise<ManagedListing> {
      checked(listingId)
      return parseManagedListing((await client.post(`${base}/${listingId}/hide`, { token: await token(), signal })).data)
    },
    async listMedia(listingId: string, signal?: AbortSignal): Promise<OwnerMediaPageResult> {
      checked(listingId)
      return parseOwnerMediaPage((await client.get(`${base}/${listingId}/media`, { query: { limit: 100, offset: 0 }, token: await token(), signal })).data)
    },
    async uploadMedia(listingId: string, file: Blob, signal?: AbortSignal): Promise<UploadedFile> {
      checked(listingId)
      const form = new FormData()
      form.append('file', file)
      return parseUploadedFile((await client.post(`${base}/${listingId}/media`, { form, token: await token(), signal })).data)
    },
    /** The private image bytes (an <img src> cannot send the token): the caller owns, and must revoke, any object URL. */
    async getMediaBlob(listingId: string, mediaId: string, signal?: AbortSignal): Promise<Blob> {
      checked(listingId, mediaId)
      const response = await client.get(`${base}/${listingId}/media/${mediaId}/content`, { token: await token(), signal, responseType: 'blob' })
      if (!response.blob) throw invalid()
      return response.blob
    },
  }
}

export type LandlordApi = ReturnType<typeof createLandlordApi>
