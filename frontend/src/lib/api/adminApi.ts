// Admin listing moderation endpoints (all need a Bearer token and the `admin` role; the reviewer always comes from the token).
//   GET  /api/v1/admin/listing-versions?status&limit&offset                       -> ModerationQueue
//   GET  /api/v1/admin/listing-versions/{id}                                      -> ManagedVersion
//   POST /api/v1/admin/listing-versions/{id}/moderation                           -> 204
//   GET  /api/v1/admin/listing-versions/{id}/images/{image_id}/content            -> image bytes
import { ApiError, api as defaultClient, type ApiClient } from './client.ts'
import { parseManagedVersion, type ManagedVersion } from './landlordApi.ts'

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const REASON_MAX = 200

export interface ModerationQueueItem { id: string; listing_id: string; version_number: number; status: string; title: string; submitted_at: string | null }
export type ModerationDecision = 'approved' | 'rejected' | 'needs_more_info'

function invalid(): ApiError {
  return new ApiError({ kind: 'invalid_response', status: 200, code: 'INVALID_RESPONSE' })
}
const uuid = (v: unknown): string => { if (typeof v !== 'string' || !UUID.test(v)) throw invalid(); return v }
const text = (v: unknown): string => { if (typeof v !== 'string') throw invalid(); return v }

function parseQueueItem(raw: unknown): ModerationQueueItem {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) throw invalid()
  const r = raw as Record<string, unknown>
  if (typeof r.version_number !== 'number' || !Number.isSafeInteger(r.version_number)) throw invalid()
  return {
    id: uuid(r.id), listing_id: uuid(r.listing_id), version_number: r.version_number, status: text(r.status), title: text(r.title),
    submitted_at: r.submitted_at === null || r.submitted_at === undefined ? null : text(r.submitted_at),
  }
}

function parseQueue(data: unknown): { items: ModerationQueueItem[]; hasMore: boolean } {
  if (typeof data !== 'object' || data === null || Array.isArray(data)) throw invalid()
  const r = data as Record<string, unknown>
  if (!Array.isArray(r.items) || typeof r.has_more !== 'boolean') throw invalid()
  return { items: r.items.map(parseQueueItem), hasMore: r.has_more }
}

export function createAdminApi(getToken: () => Promise<string | null>, client: ApiClient = defaultClient) {
  async function token(): Promise<string> {
    const value = await getToken()
    if (!value) throw new ApiError({ kind: 'http', status: 401, code: 'AUTHENTICATION_REQUIRED' })
    return value
  }
  const checked = (...ids: string[]) => { if (!ids.every((id) => UUID.test(id))) throw new TypeError('Invalid id') }
  const base = '/api/v1/admin/listing-versions'

  return {
    async listPendingVersions(offset: number, signal?: AbortSignal): Promise<{ items: ModerationQueueItem[]; hasMore: boolean }> {
      return parseQueue((await client.get(base, { query: { status: 'pending_review', limit: 20, offset }, token: await token(), signal })).data)
    },
    async getVersion(versionId: string, signal?: AbortSignal): Promise<ManagedVersion> {
      checked(versionId)
      return parseManagedVersion((await client.get(`${base}/${versionId}`, { token: await token(), signal })).data)
    },
    async moderate(versionId: string, decision: ModerationDecision, reason: string | null, signal?: AbortSignal): Promise<void> {
      checked(versionId)
      let json: { decision: ModerationDecision; reason?: string } = { decision }
      if (decision !== 'approved') {
        const trimmed = (reason ?? '').trim()
        if (trimmed.length === 0 || trimmed.length > REASON_MAX) throw new TypeError('A reason of 1-200 characters is required')
        json = { decision, reason: trimmed }
      }
      const response = await client.post(`${base}/${versionId}/moderation`, { json, token: await token(), signal })
      if (response.status !== 204) throw invalid()
    },
    /** The private image bytes (an <img src> cannot send the token): the caller owns, and must revoke, any object URL. */
    async getVersionImageBlob(versionId: string, imageId: string, signal?: AbortSignal): Promise<Blob> {
      checked(versionId, imageId)
      const response = await client.get(`${base}/${versionId}/images/${imageId}/content`, { token: await token(), signal, responseType: 'blob' })
      if (!response.blob) throw invalid()
      return response.blob
    },
  }
}

export type AdminApi = ReturnType<typeof createAdminApi>
