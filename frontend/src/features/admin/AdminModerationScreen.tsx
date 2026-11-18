import { useEffect, useRef, useState } from 'react'
import StatusState from '../../components/ui/StatusState'
import { createAdminApi, type ModerationDecision, type ModerationQueueItem } from '../../lib/api/adminApi'
import type { ManagedVersion } from '../../lib/api/landlordApi'
import { isApiError } from '../../lib/api/client'
import { getAccessToken } from '../../lib/auth/session'
import { areaText, costText, dateText, depositText, rentText } from '../safe-room/roomPresentation'
import { REASON_MAX, canSubmit, moderationErrorText } from './moderationForm'
import '../../components/ui/ui.css'
import './admin.css'

const adminApi = createAdminApi(getAccessToken)

interface Props {
  /** Resolves with an error message, or nothing on success (the app then leaves this screen). */
  onSignOut: () => Promise<string | void>
  /** Present only when the account also has a tenant or landlord role. */
  onBackToApp?: () => void
}

type Queue = { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; items: ModerationQueueItem[]; hasMore: boolean; loadingMore: boolean }

export default function AdminModerationScreen({ onSignOut, onBackToApp }: Props) {
  const [queue, setQueue] = useState<Queue>({ status: 'loading' })
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  // Latest selection for async callbacks: a moderation answer may arrive after the admin opened another version.
  const selectedRef = useRef<string | null>(null)
  useEffect(() => { selectedRef.current = selectedId }, [selectedId])
  const [signingOut, setSigningOut] = useState(false)

  const [attempt, setAttempt] = useState(0)
  // The in-flight "Tải thêm" request: aborted on unmount and on every reload so an older page never overwrites a newer queue.
  const moreController = useRef<AbortController | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    adminApi.listPendingVersions(0, controller.signal).then(
      (page) => { if (!controller.signal.aborted) setQueue({ status: 'ready', items: page.items, hasMore: page.hasMore, loadingMore: false }) },
      (error) => { if (!controller.signal.aborted) setQueue({ status: 'error', message: moderationErrorText(error) }) },
    )
    return () => { controller.abort(); moreController.current?.abort() }
  }, [attempt])

  function reloadQueue() {
    moreController.current?.abort()
    setQueue({ status: 'loading' })
    setAttempt((n) => n + 1)
  }

  async function loadMore() {
    if (queue.status !== 'ready' || queue.loadingMore) return
    const { items } = queue
    setQueue({ ...queue, loadingMore: true })
    const controller = new AbortController()
    moreController.current = controller
    try {
      const page = await adminApi.listPendingVersions(items.length, controller.signal)
      if (controller.signal.aborted) return
      const known = new Set(items.map((item) => item.id))
      setQueue({ status: 'ready', items: [...items, ...page.items.filter((item) => !known.has(item.id))], hasMore: page.hasMore, loadingMore: false })
    } catch (error) {
      if (controller.signal.aborted) return
      setQueue({ status: 'ready', items, hasMore: true, loadingMore: false })
      setNotice(moderationErrorText(error))
    }
  }

  async function signOut() {
    if (signingOut) return
    setSigningOut(true)
    const failure = await onSignOut()
    if (!failure) return // signed out: this screen is unmounted
    setSigningOut(false)
    setNotice(failure)
  }

  function finished(versionId: string) {
    // A moderated item shifts the server's pending list by one, so a page requested before that has an unreliable offset: drop it
    // (the next "Tải thêm" starts from the number of items shown, which is right again) instead of merging a possibly shifted page.
    moreController.current?.abort()
    setQueue((current) => (current.status === 'ready' ? { ...current, items: current.items.filter((item) => item.id !== versionId), loadingMore: false } : current))
    if (selectedRef.current !== versionId) return
    setSelectedId(null)
    setNotice('')
  }

  function handledByAnother(versionId: string, message: string) {
    // Always reload; the message and the close only apply while that version is still the one on screen.
    if (selectedRef.current === versionId) { setSelectedId(null); setNotice(message) }
    reloadQueue()
  }

  return (
    <main className="admin-screen" aria-label="Kiểm duyệt tin đăng">
      <header className="admin-header">
        <h1>Kiểm duyệt tin đăng</h1>
        <div className="admin-header__actions">
          {onBackToApp && <button className="sn-button sn-button--secondary" type="button" onClick={onBackToApp}>Về ứng dụng</button>}
          <button className="sn-button sn-button--secondary" type="button" aria-disabled={signingOut} onClick={() => void signOut()}>Đăng xuất</button>
        </div>
      </header>
      {notice && <p className="admin-notice" role="alert">{notice}</p>}

      {selectedId ? (
        <ModerationDetail key={selectedId} versionId={selectedId} onBack={() => { setSelectedId(null); setNotice('') }} onDone={finished} onConflict={handledByAnother} />
      ) : queue.status === 'loading' ? (
        <StatusState kind="loading" title="Đang tải hàng chờ…" message="Các tin chờ duyệt đang được tải." />
      ) : queue.status === 'error' ? (
        <StatusState kind="error" title="Không tải được hàng chờ" message={queue.message} onRetry={reloadQueue} />
      ) : queue.items.length === 0 ? (
        <StatusState kind="empty" message="Không có tin chờ duyệt." />
      ) : (
        <section aria-label="Tin chờ duyệt">
          <ul className="admin-queue">
            {queue.items.map((item) => (
              <li key={item.id}>
                <button type="button" onClick={() => { setNotice(''); setSelectedId(item.id) }}>
                  <b>{item.title}</b>
                  <small>Phiên bản {item.version_number}{item.submitted_at ? ` · gửi ${dateText(item.submitted_at)}` : ''}</small>
                </button>
              </li>
            ))}
          </ul>
          {queue.hasMore && <button className="sn-button sn-button--secondary" type="button" aria-disabled={queue.loadingMore} onClick={() => void loadMore()}>{queue.loadingMore ? 'Đang tải…' : 'Tải thêm'}</button>}
        </section>
      )}
    </main>
  )
}

type Images = Record<string, string | 'error'>

function ModerationDetail({ versionId, onBack, onDone, onConflict }: { versionId: string; onBack: () => void; onDone: (versionId: string) => void; onConflict: (versionId: string, message: string) => void }) {
  const [state, setState] = useState<{ status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; version: ManagedVersion }>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const [imageState, setImageState] = useState<{ owner: string; map: Images }>({ owner: '', map: {} })
  const mounted = useRef(true)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    adminApi.getVersion(versionId, controller.signal).then(
      (version) => { if (!controller.signal.aborted) setState({ status: 'ready', version }) },
      (failure) => { if (!controller.signal.aborted) setState({ status: 'error', message: moderationErrorText(failure) }) },
    )
    return () => controller.abort()
  }, [versionId, attempt])

  const version = state.status === 'ready' ? state.version : null
  // Private bytes need the token, so each image is fetched as a blob; its object URL is revoked as soon as this view is left.
  useEffect(() => {
    if (!version) return
    const controller = new AbortController()
    const urls: string[] = []
    for (const image of version.images) {
      adminApi.getVersionImageBlob(version.id, image.id, controller.signal).then(
        (blob) => {
          if (controller.signal.aborted) return
          const url = URL.createObjectURL(blob)
          urls.push(url)
          setImageState((current) => ({ owner: version.id, map: { ...(current.owner === version.id ? current.map : {}), [image.id]: url } }))
        },
        () => { if (!controller.signal.aborted) setImageState((current) => ({ owner: version.id, map: { ...(current.owner === version.id ? current.map : {}), [image.id]: 'error' } })) },
      )
    }
    return () => { controller.abort(); urls.forEach((url) => URL.revokeObjectURL(url)) }
  }, [version])

  async function submit(decision: ModerationDecision, confirmText: string) {
    if (busy || !canSubmit(decision, reason)) return
    if (!window.confirm(confirmText)) return
    setBusy(true)
    setError('')
    try {
      await adminApi.moderate(versionId, decision, decision === 'approved' ? null : reason)
      onDone(versionId)
    } catch (failure) {
      // A 409 still reloads the queue after the detail was left; nothing else touches the unmounted detail.
      if (isApiError(failure) && failure.status === 409) { onConflict(versionId, moderationErrorText(failure)); return }
      if (!mounted.current) return
      setBusy(false)
      setError(moderationErrorText(failure))
    }
  }

  // Only the images that belong to the version on screen are ever rendered.
  const images: Images = version && imageState.owner === version.id ? imageState.map : {}
  const length = reason.trim().length
  const remaining = REASON_MAX - length
  const disabledFor = (decision: ModerationDecision) => busy || !canSubmit(decision, reason)

  return (
    <section className="admin-detail" aria-label="Chi tiết tin chờ duyệt">
      <button className="admin-back" type="button" onClick={onBack}>Quay lại hàng chờ</button>
      {state.status === 'loading' && <StatusState kind="loading" title="Đang tải tin…" message="Chi tiết tin đang được tải." />}
      {state.status === 'error' && <StatusState kind="error" title="Không tải được tin" message={state.message} onRetry={() => { setState({ status: 'loading' }); setAttempt((n) => n + 1) }} />}
      {version && (
        <>
          <h2>{version.title}</h2>
          <p className="admin-detail__meta">Phiên bản {version.version_number}</p>
          <p className="admin-detail__description">{version.description}</p>
          <dl className="admin-facts">
            <dt>Địa chỉ</dt><dd>{[version.address_line, version.ward, version.district, version.province].filter(Boolean).join(', ')}</dd>
            <dt>Giá thuê</dt><dd>{rentText(version.rent_vnd)}</dd>
            <dt>Đặt cọc</dt><dd>{depositText(version.deposit_vnd)}</dd>
            <dt>Diện tích</dt><dd>{areaText(version.area_m2)}</dd>
            <dt>Tình trạng</dt><dd>{version.availability === 'available' ? 'Còn phòng' : version.availability}</dd>
            {version.available_from && <><dt>Có thể vào ở từ</dt><dd>{dateText(version.available_from)}</dd></>}
            <dt>Tiện ích</dt><dd>{version.amenities.length ? version.amenities.join(', ') : 'Không có'}</dd>
          </dl>
          <h3>Chi phí khác</h3>
          {version.costs.length === 0 ? <p>Chưa có chi phí nào.</p> : (
            <ul className="admin-costs">
              {version.costs.map((cost) => <li key={cost.cost_type}><b>{cost.cost_type}</b> <span>{costText(cost)}</span>{cost.notes && <small>{cost.notes}</small>}</li>)}
            </ul>
          )}
          <h3>Ảnh</h3>
          {version.images.length === 0 ? <p>Tin chưa có ảnh.</p> : (
            <ul className="admin-images">
              {[...version.images].sort((a, b) => a.display_order - b.display_order).map((image) => (
                <li key={image.id}>
                  {images[image.id] === undefined ? <span className="admin-images__note">Đang tải ảnh…</span>
                    : images[image.id] === 'error' ? <span className="admin-images__note">Không tải được ảnh</span>
                      : <img src={images[image.id]} alt={image.alt_text ?? 'Ảnh phòng'} />}
                </li>
              ))}
            </ul>
          )}

          <p className="admin-hint">Duyệt không làm tin hiển thị nếu chủ trọ đang ẩn tin.</p>
          <label className="admin-reason" htmlFor="admin-reason">Lý do (bắt buộc khi yêu cầu bổ sung hoặc từ chối)</label>
          <textarea id="admin-reason" value={reason} rows={3} onChange={(event) => setReason(event.target.value)} aria-describedby="admin-reason-count" />
          <p id="admin-reason-count" className={`admin-count${remaining < 0 ? ' is-over' : ''}`}>{remaining >= 0 ? `${remaining} ký tự còn lại` : `Vượt quá ${-remaining} ký tự`}</p>
          {error && <p className="admin-notice" role="alert">{error}</p>}
          <div className="admin-actions">
            <button className="sn-button sn-button--primary" type="button" aria-disabled={disabledFor('approved')} onClick={() => void submit('approved', 'Duyệt tin này?')}>Duyệt</button>
            <button className="sn-button sn-button--secondary" type="button" aria-disabled={disabledFor('needs_more_info')} onClick={() => void submit('needs_more_info', 'Gửi yêu cầu bổ sung cho chủ trọ?')}>Yêu cầu bổ sung</button>
            <button className="sn-button sn-button--secondary admin-actions__reject" type="button" aria-disabled={disabledFor('rejected')} onClick={() => void submit('rejected', 'Từ chối tin này?')}>Từ chối</button>
          </div>
        </>
      )}
    </section>
  )
}
