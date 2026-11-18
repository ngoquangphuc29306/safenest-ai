import { isNoticeReleasable, type DataNotice } from './dataNotice.ts'

export type GateEnv = Readonly<Record<string, string | undefined>>
export type GateReason = 'forced' | 'vercel preview' | 'vercel development' | 'vercel production' | 'vercel env missing' | 'vercel env unknown' | 'not vercel'

// SAFENEST_REQUIRE_APPROVED_NOTICE: build-time only; never read via import.meta.env; not a client variable.
// Fail closed on Vercel: only an explicit preview/development environment skips the gate; a missing or unrecognised VERCEL_ENV keeps it ON.
export function noticeGateMode(env: GateEnv): { on: boolean; reason: GateReason } {
  if (env.SAFENEST_REQUIRE_APPROVED_NOTICE === 'true') return { on: true, reason: 'forced' }
  if (env.VERCEL !== '1') return { on: false, reason: 'not vercel' }
  switch (env.VERCEL_ENV) {
    case 'preview': return { on: false, reason: 'vercel preview' }
    case 'development': return { on: false, reason: 'vercel development' }
    case 'production': return { on: true, reason: 'vercel production' }
    case undefined:
    case '': return { on: true, reason: 'vercel env missing' }
    default: return { on: true, reason: 'vercel env unknown' }
  }
}

// Format: `...: status=<status>, policyUrl=<missing|invalid|ok>[, paragraphs=empty]`. Never includes notice text or the URL itself.
export function noticeGateFailure(notice: DataNotice): string | null {
  if (isNoticeReleasable(notice)) return null
  const urlState = !notice.policyUrl
    ? 'missing'
    : isNoticeReleasable({ ...notice, status: 'approved', paragraphs: ['x'] }) ? 'ok' : 'invalid'
  const paragraphs = notice.paragraphs.length === 0 ? ', paragraphs=empty' : ''
  return `Data-processing notice is not releasable: status=${notice.status}, policyUrl=${urlState}${paragraphs}`
}
