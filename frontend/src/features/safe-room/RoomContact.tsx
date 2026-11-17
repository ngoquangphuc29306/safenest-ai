// The landlord's phone for one public listing (GET /api/v1/rooms/{id}/contact). Requested ONLY when the person presses the
// button, with the signed-in session's token. The number lives in this component's state and nowhere else (no URL, storage,
// log or cache); the parent gives this component a key of room + user, so a change of either starts from nothing.
import { useEffect, useRef, useState } from 'react'
import { Copy, Phone } from 'lucide-react'
import { getAccessToken } from '../../lib/auth/session'
import { fetchRoomContact } from './roomApi'
import { describeContactError } from './roomErrors'

export default function RoomContact({ listingId }: { listingId: string }) {
  const [phone, setPhone] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [copyNote, setCopyNote] = useState('')
  // Aborted when the component goes away: a late answer is then discarded.
  const scope = useRef<AbortController | null>(null)
  const inFlight = useRef(false)
  const phoneRef = useRef<HTMLParagraphElement>(null)

  useEffect(() => {
    const controller = new AbortController()
    scope.current = controller
    return () => controller.abort()
  }, [])

  // The pressed button is replaced by the number: focus follows it.
  useEffect(() => { if (phone) phoneRef.current?.focus() }, [phone])

  async function showPhone() {
    const current = scope.current
    if (!current || inFlight.current) return // single flight: a double tap is one request
    inFlight.current = true
    setBusy(true)
    setError('')
    try {
      const contact = await fetchRoomContact(listingId, getAccessToken, current.signal)
      if (!current.signal.aborted) setPhone(contact.phone)
    } catch (failure) {
      if (!current.signal.aborted) setError(describeContactError(failure))
    } finally {
      inFlight.current = false
      if (!current.signal.aborted) setBusy(false)
    }
  }

  async function copyPhone() {
    if (!phone) return
    try {
      await navigator.clipboard.writeText(phone)
      setCopyNote('Đã sao chép số điện thoại.')
    } catch {
      setCopyNote('Không sao chép được tự động. Hãy nhấn giữ số điện thoại để sao chép.')
    }
  }

  return (
    <section className="room-detail__section" aria-labelledby="live-room-contact">
      <h2 id="live-room-contact">Liên hệ chủ trọ</h2>
      <div className="room-detail__card live-room__contact">
        {phone ? (
          <>
            <p className="live-room__phone" ref={phoneRef} tabIndex={-1}>{phone}</p>
            <div className="live-room__contact-actions">
              <a href={`tel:${phone}`}><Phone size={18} aria-hidden="true" />Gọi</a>
              <button type="button" onClick={() => { void copyPhone() }}><Copy size={18} aria-hidden="true" />Sao chép số</button>
            </div>
            {copyNote && <p className="live-room__contact-note" role="status">{copyNote}</p>}
          </>
        ) : (
          <button className="live-room__contact-button" type="button" disabled={busy} aria-busy={busy} onClick={() => { void showPhone() }}>
            <Phone size={18} aria-hidden="true" />{busy ? 'Đang lấy số điện thoại…' : 'Xem số điện thoại chủ trọ'}
          </button>
        )}
        {error && <p className="live-room__contact-error" role="alert">{error}</p>}
        <p className="live-room__contact-note">Số điện thoại chỉ hiển thị khi chủ trọ đã đồng ý chia sẻ.</p>
      </div>
    </section>
  )
}
