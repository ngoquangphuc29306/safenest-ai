import { useId } from 'react'
import { DATA_NOTICE } from './dataNotice.ts'
import { ACKNOWLEDGEMENT_HINT } from './pageMessages.ts'
import './pages.css'

interface DataNoticeProps { checked: boolean; onChange(value: boolean): void; disabled: boolean }

export function DataNotice({ checked, onChange, disabled }: DataNoticeProps) {
  const { status, paragraphs, acknowledgementLabel, policyUrl } = DATA_NOTICE
  const hintId = useId()
  return (
    <section className="data-notice" aria-label="Thông báo xử lý dữ liệu">
      {status === 'test-placeholder' && <p className="data-notice__badge">Nội dung thử nghiệm, chưa được duyệt</p>}
      {paragraphs.map((text) => <p key={text} className="data-notice__text">{text}</p>)}
      {policyUrl && <a className="data-notice__link" href={policyUrl} target="_blank" rel="noopener noreferrer">Xem chính sách</a>}
      <label className="data-notice__ack">
        <input type="checkbox" checked={checked} disabled={disabled} onChange={(event) => onChange(event.target.checked)}
          aria-describedby={checked ? undefined : hintId} />
        <span>{acknowledgementLabel}</span>
      </label>
      {/* Start stays disabled until this is ticked; the hint says why. */}
      {!checked && <p id={hintId} className="data-notice__text">{ACKNOWLEDGEMENT_HINT}</p>}
    </section>
  )
}
