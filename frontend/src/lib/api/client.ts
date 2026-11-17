// Shared fetch client for the SafeNest FastAPI backend (docs/api/FRONTEND_API_INTEGRATION.md, API_CONTRACT.md).
//
// Deliberately small: it builds the request, attaches an OPTIONAL Bearer token that the caller passes explicitly, and turns
// every failure into one structured `ApiError`. It never retries, never generates an Idempotency-Key, never redirects,
// never logs, and never signs the user out: those decisions belong to the call sites and the UI.
//
// Note: relative imports in `src/lib` carry the `.ts` extension so the dependency-free tests in `frontend/tests` can run
// them directly with `node --test` (type stripping). `allowImportingTsExtensions` makes this valid for tsc and Vite too.

export type ApiErrorKind = 'http' | 'network' | 'invalid_response'

/** User-facing (safe) Vietnamese text per backend error code; the raw backend message is never surfaced. */
const messageByCode: Record<string, string> = {
  AUTHENTICATION_REQUIRED: 'Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Vui lòng đăng nhập lại.',
  FORBIDDEN: 'Bạn không có quyền thực hiện thao tác này.',
  RESOURCE_NOT_ACCESSIBLE: 'Không tìm thấy nội dung được yêu cầu.',
  VALIDATION_ERROR: 'Thông tin gửi đi chưa hợp lệ.',
  INVALID_REQUEST: 'Yêu cầu không hợp lệ.',
  INVALID_MULTIPART: 'Tệp tải lên không hợp lệ.',
  FILE_TOO_LARGE: 'Tệp quá lớn (tối đa 20 MiB).',
  REQUEST_TOO_LARGE: 'Yêu cầu quá lớn.',
  UNSUPPORTED_MEDIA_TYPE: 'Định dạng tệp không được hỗ trợ.',
  CONTRACT_NOT_READY: 'Hợp đồng chưa sẵn sàng. Vui lòng thử lại sau.',
  IDEMPOTENCY_CONFLICT: 'Yêu cầu này trùng với một yêu cầu khác có nội dung khác.',
  INVALID_STATE: 'Thao tác không phù hợp với trạng thái hiện tại.',
  RATE_LIMIT_EXCEEDED: 'Bạn thao tác quá nhanh. Vui lòng thử lại sau ít phút.',
  FEATURE_NOT_ENABLED: 'Tính năng này hiện chưa được bật.',
  DEPENDENCY_UNAVAILABLE: 'Dịch vụ tạm thời không khả dụng. Vui lòng thử lại sau.',
  NETWORK_ERROR: 'Không thể kết nối tới máy chủ SafeNest.',
  REQUEST_TIMEOUT: 'Máy chủ phản hồi quá chậm. Vui lòng thử lại.',
  INVALID_RESPONSE: 'Máy chủ trả về dữ liệu không đúng định dạng.',
}

function userMessageFor(status: number, code: string): string {
  const known = messageByCode[code]
  if (known) return known
  if (status === 401) return messageByCode.AUTHENTICATION_REQUIRED
  if (status === 403) return messageByCode.FORBIDDEN
  if (status === 404) return messageByCode.RESOURCE_NOT_ACCESSIBLE
  if (status === 429) return messageByCode.RATE_LIMIT_EXCEEDED
  if (status === 503) return messageByCode.DEPENDENCY_UNAVAILABLE
  return 'Đã xảy ra lỗi. Vui lòng thử lại sau.'
}

export interface ApiErrorInit {
  kind: ApiErrorKind
  /** HTTP status; 0 when no response was received. */
  status: number
  code: string
  requestId?: string | null
  details?: Record<string, unknown>
  retryAfterSeconds?: number | null
  location?: string | null
}

/** Every failed request. `message` is already safe to show to the user. */
export class ApiError extends Error {
  readonly kind: ApiErrorKind
  readonly status: number
  readonly code: string
  readonly requestId: string | null
  readonly details: Record<string, unknown>
  readonly retryAfterSeconds: number | null
  readonly location: string | null

  constructor(init: ApiErrorInit, options?: { cause?: unknown }) {
    super(userMessageFor(init.status, init.code), options)
    this.name = 'ApiError'
    this.kind = init.kind
    this.status = init.status
    this.code = init.code
    this.requestId = init.requestId ?? null
    this.details = init.details ?? {}
    this.retryAfterSeconds = init.retryAfterSeconds ?? null
    this.location = init.location ?? null
  }
}

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError
}

export type QueryValue = string | number | boolean | undefined | null

export interface ApiRequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE'
  /** Absolute path starting with a single "/", e.g. "/api/v1/rooms". Never a full URL. */
  query?: Record<string, QueryValue>
  /** Extra headers such as `Idempotency-Key`, passed through unchanged. `Authorization` must use `token`. */
  headers?: Record<string, string>
  /** JSON request body. Mutually exclusive with `form`. */
  json?: unknown
  /** Multipart body. The browser sets the Content-Type boundary; it is never set here. */
  form?: FormData
  /** Bearer access token. Attached only when given: public endpoints never receive one by default. */
  token?: string | null
  signal?: AbortSignal
  /** Per-request time limit in ms (headers AND body). Default 120 s; a timeout is a `network` ApiError with code REQUEST_TIMEOUT. */
  timeoutMs?: number
  /** 'blob' reads a successful body as bytes (private images); errors are still read as the JSON envelope. Default 'json'. */
  responseType?: 'json' | 'blob'
}

// 120 s, not 30: an idle free Render instance (0.1 CPU) needs about 80 s to wake and import the app (measured 76 s); the first request waits.
export const DEFAULT_TIMEOUT_MS = 120_000

export interface ApiResponse {
  status: number
  /** Parsed JSON, or null for an empty body (204 and other empty responses). Call sites validate the shape. */
  data: unknown
  /** The body bytes; only set for `responseType: 'blob'`. */
  blob?: Blob
  headers: Headers
  /** `Location` header, e.g. the status URL of a 202 response. */
  location: string | null
  /** `Retry-After` in whole seconds when it is a positive integer. */
  retryAfterSeconds: number | null
}

export interface ApiClientOptions {
  /** Backend origin; empty means same origin. Defaults to `VITE_API_BASE_URL`. */
  baseUrl?: string
  /** Injected for tests; defaults to the global `fetch` resolved at call time. */
  fetchImpl?: typeof fetch
}

function positiveInteger(value: string | null): number | null {
  if (value === null || !/^\d+$/.test(value.trim())) return null
  const seconds = Number(value)
  return Number.isSafeInteger(seconds) && seconds > 0 ? seconds : null
}

function buildQuery(query: Record<string, QueryValue> | undefined): string {
  if (!query) return ''
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== '') params.set(key, String(value))
  }
  const text = params.toString()
  return text ? `?${text}` : ''
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/** Reads `{error:{code,message,request_id,details?}}`; anything else is treated as an unknown error for that status. */
function readEnvelope(body: unknown): { code: string; requestId: string | null; details: Record<string, unknown> } | null {
  if (!isRecord(body) || !isRecord(body.error)) return null
  const { code, request_id: requestId, details } = body.error
  if (typeof code !== 'string' || code.length === 0 || code.length > 64) return null
  return {
    code,
    requestId: typeof requestId === 'string' ? requestId : null,
    details: isRecord(details) ? details : {},
  }
}

function checkedToken(token: string): string {
  if (token.length === 0 || /\s/.test(token)) throw new TypeError('The access token is not a valid Bearer credential')
  return token
}

/** The configured backend origin without a trailing slash; empty means same origin. Also used for public <img> addresses. */
export const API_BASE_URL = ((import.meta.env?.VITE_API_BASE_URL as string | undefined) ?? '').replace(/\/$/, '')

export function createApiClient(options: ApiClientOptions = {}) {
  const baseUrl = options.baseUrl === undefined ? API_BASE_URL : options.baseUrl.replace(/\/$/, '')
  const send: typeof fetch = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init))

  async function request(path: string, init: ApiRequestOptions = {}): Promise<ApiResponse> {
    // The token is only ever sent to the configured backend: reject anything that could change the destination.
    if (!path.startsWith('/') || path.startsWith('//')) throw new TypeError('The API path must start with a single "/"')
    const method = init.method ?? 'GET'
    if (init.json !== undefined && init.form !== undefined) throw new TypeError('Use either json or form, not both')
    if (method === 'GET' && (init.json !== undefined || init.form !== undefined)) throw new TypeError('A GET request has no body')

    const wantsBlob = init.responseType === 'blob'
    const headers = new Headers({ Accept: wantsBlob ? 'image/jpeg, image/png, application/json' : 'application/json' })
    for (const [name, value] of Object.entries(init.headers ?? {})) {
      if (name.toLowerCase() === 'authorization') throw new TypeError('Pass the access token through the token option')
      headers.set(name, value)
    }
    if (init.token) headers.set('Authorization', `Bearer ${checkedToken(init.token)}`)

    let body: BodyInit | undefined
    if (init.form !== undefined) {
      body = init.form
    } else if (init.json !== undefined) {
      body = JSON.stringify(init.json)
      headers.set('Content-Type', 'application/json')
    }

    // One controller carries both the caller's cancellation and the time limit; a limit that fires is not a cancellation.
    const limit = new AbortController()
    let timedOut = false
    const cancel = () => limit.abort()
    if (init.signal?.aborted) limit.abort()
    else init.signal?.addEventListener('abort', cancel, { once: true })
    const timer = setTimeout(() => { timedOut = true; limit.abort() }, init.timeoutMs ?? DEFAULT_TIMEOUT_MS)
    const cleanup = () => { clearTimeout(timer); init.signal?.removeEventListener('abort', cancel) }
    const failure = (error: unknown, status: number, extra: { location?: string | null; retryAfterSeconds?: number | null } = {}) => {
      if (init.signal?.aborted) return error // cancellation is not a failure: callers check `signal.aborted`
      return new ApiError({ kind: 'network', status, code: timedOut ? 'REQUEST_TIMEOUT' : 'NETWORK_ERROR', ...extra }, { cause: error })
    }

    let response: Response
    try {
      response = await send(`${baseUrl}${path}${buildQuery(init.query)}`, {
        method,
        headers,
        body,
        signal: limit.signal,
        credentials: 'omit',
      })
    } catch (error) {
      cleanup()
      throw failure(error, 0)
    }

    const location = response.headers.get('Location')
    const retryAfterSeconds = positiveInteger(response.headers.get('Retry-After'))
    let text = ''
    let blob: Blob | undefined
    try {
      if (wantsBlob && response.ok) blob = await response.blob()
      else text = await response.text()
    } catch (error) {
      cleanup()
      throw failure(error, response.status, { location, retryAfterSeconds })
    }
    cleanup()
    let data: unknown = null
    let malformed = false
    if (text.trim().length > 0) {
      try {
        data = JSON.parse(text)
      } catch {
        malformed = true
      }
    }

    if (!response.ok) {
      const envelope = malformed ? null : readEnvelope(data)
      throw new ApiError({
        kind: 'http',
        status: response.status,
        code: envelope?.code ?? `HTTP_${response.status}`,
        requestId: envelope?.requestId ?? null,
        details: envelope?.details ?? {},
        retryAfterSeconds,
        location,
      })
    }
    if (malformed) throw new ApiError({ kind: 'invalid_response', status: response.status, code: 'INVALID_RESPONSE', location, retryAfterSeconds })
    return { status: response.status, data, ...(blob ? { blob } : {}), headers: response.headers, location, retryAfterSeconds }
  }

  return {
    request,
    get: (path: string, options: Omit<ApiRequestOptions, 'method' | 'json' | 'form'> = {}) => request(path, { ...options, method: 'GET' }),
    post: (path: string, options: Omit<ApiRequestOptions, 'method'> = {}) => request(path, { ...options, method: 'POST' }),
    patch: (path: string, options: Omit<ApiRequestOptions, 'method'> = {}) => request(path, { ...options, method: 'PATCH' }),
    delete: (path: string, options: Omit<ApiRequestOptions, 'method' | 'json' | 'form'> = {}) => request(path, { ...options, method: 'DELETE' }),
  }
}

export type ApiClient = ReturnType<typeof createApiClient>

/** The app-wide client (reads `VITE_API_BASE_URL` once). */
export const api: ApiClient = createApiClient()
