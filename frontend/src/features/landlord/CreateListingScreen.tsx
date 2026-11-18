import { useRef } from 'react'
import type { ChangeEvent, FormEvent, ReactNode } from 'react'
import { ArrowLeft, Check, ImagePlus, RotateCw, X } from 'lucide-react'
import SafeNestBrand from '../../components/SafeNestBrand'
import StatusState from '../../components/ui/StatusState'
import LandlordNavigation from './LandlordNavigation'
import { ROOM_TYPES, type FormErrors } from './listingForm'
import { MAX_IMAGES } from './imageUploads'
import { availabilityLabel, isPubliclyVisible, statusLabel, visibilityControl, visibilityLabel } from './listingStatus'
import { useListingEditor } from './useListingEditor'
import type { LandlordNavigationDestination } from './types'
import '../../components/ui/ui.css'
import './landlord.css'
import './create-listing.css'

const amenities = ['Wi-Fi', 'Máy lạnh', 'Chỗ để xe', 'Máy giặt', 'Nhà vệ sinh riêng', 'Giờ giấc tự do']

interface CreateListingScreenProps {
  activeDestination: LandlordNavigationDestination
  onNavigate: (destination: LandlordNavigationDestination) => void
  /** The listing being edited, from `?listing=<uuid>`; null for a new one. */
  listingId: string | null
  userId: string | null
  onListingIdChange: (id: string | null) => void
  /** Development preview: nothing is sent. */
  preview?: boolean
}

export default function CreateListingScreen({ activeDestination, onNavigate, listingId, userId, onListingIdChange, preview = false }: CreateListingScreenProps) {
  const editor = useListingEditor({ listingId, userId, preview, onListingIdChange })
  const { form, errors, mode, version, listing, queue, previews } = editor
  const fileInput = useRef<HTMLInputElement>(null)
  const readOnly = mode === 'pending'
  const working = editor.busy !== null || editor.visibilityBusy
  const visibility = !preview && editor.visibilityInput ? visibilityControl(editor.visibilityInput) : null
  const canAddPhotos = !readOnly && !editor.mediaDisabled && queue.length < MAX_IMAGES

  function navigate(destination: LandlordNavigationDestination) {
    if (destination === activeDestination) return
    if (editor.dirty && !window.confirm('Bạn có thay đổi chưa lưu. Rời khỏi màn hình này sẽ bỏ các thay đổi đó. Bạn có muốn tiếp tục?')) return
    onNavigate(destination)
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void editor.saveDraft()
  }

  function onFilesSelected(event: ChangeEvent<HTMLInputElement>) {
    const selected = Array.from(event.currentTarget.files ?? [])
    event.currentTarget.value = ''
    void editor.addPhotos(selected)
  }

  if (editor.phase === 'loading' || editor.phase === 'notfound' || editor.phase === 'error') {
    return (
      <main className="safe-room landlord-create" aria-label="Đăng tin cho thuê">
        <header className="landlord-create__header safenest-centered-header"><SafeNestBrand /><h1>Đăng tin cho thuê</h1></header>
        <div className="landlord-create__scroll">
          {editor.phase === 'loading' && <StatusState kind="loading" message="Đang tải tin đăng…" />}
          {editor.phase === 'error' && <StatusState kind="error" title="Không tải được tin đăng" message={editor.loadMessage} onRetry={editor.reload} />}
          {editor.phase === 'notfound' && <StatusState kind="empty" title="Không tìm thấy tin đăng" message={editor.loadMessage} action={{ label: 'Về danh sách phòng', onClick: () => onNavigate('rooms') }} />}
        </div>
        <LandlordNavigation activeDestination={activeDestination} onNavigate={navigate} />
      </main>
    )
  }

  return (
    <main className="safe-room landlord-create" aria-label="Đăng tin cho thuê">
      <header className="landlord-create__header safenest-centered-header">
        <SafeNestBrand />
        <h1>Đăng tin cho thuê</h1>
      </header>

      <form className="landlord-create__form" onSubmit={onSubmit} noValidate>
        <div className="landlord-create__scroll">
          {listing && version && (
            <section className="landlord-create__state" aria-label="Trạng thái tin đăng">
              <p><b>Trạng thái:</b> <span className={`landlord-status is-${version.status}`}>{statusLabel(version.status)}</span> · {visibilityLabel(listing)}</p>
              {visibility && <>
                <p>{visibility.hint}</p>
                {visibility.action !== null && (
                  // aria-disabled (not disabled) keeps keyboard focus on the control while the request runs.
                  <button className="sn-button sn-button--secondary" type="button" aria-disabled={editor.visibilityBusy || editor.busy !== null} onClick={() => { if (!editor.visibilityBusy && editor.busy === null) void editor.setVisibility(visibility.action === 'show') }}>{visibility.buttonLabel}</button>
                )}
              </>}
              {mode === 'pending' && <p>Tin đang chờ duyệt nên chưa thể chỉnh sửa.</p>}
              {version.status === 'rejected' && version.rejection_reason && <p className="landlord-create__error">Lý do từ chối: {version.rejection_reason}</p>}
              {mode === 'reopen' && <p>Lưu sẽ tạo một phiên bản nháp mới; phiên bản đã {version.status === 'approved' ? 'duyệt' : version.status === 'rejected' ? 'bị từ chối' : 'rút'} được giữ nguyên.{isPubliclyVisible(listing) ? ' Tin hiện tại vẫn hiển thị công khai cho đến khi bản mới được duyệt.' : ''}</p>}
            </section>
          )}

          <fieldset className="landlord-create__fieldset" disabled={readOnly || working}>
            <Section title="1. Thông tin phòng">
              <Field id="listing-title" label="Tên tin đăng" required error={errors.title}>
                {(props) => <input {...props} value={form.title} maxLength={200} onChange={(event) => editor.update('title', event.currentTarget.value)} placeholder="VD: Phòng trọ gần Đại học Bách Khoa" />}
              </Field>
              <div className="landlord-create__field-grid">
                <Field id="listing-room-type" label="Loại phòng" required error={errors.roomType}>
                  {(props) => (
                    <select {...props} value={form.roomType} onChange={(event) => editor.update('roomType', event.currentTarget.value)}>
                      <option value="">Chọn loại phòng</option>
                      {ROOM_TYPES.map((roomType) => <option key={roomType} value={roomType}>{roomType}</option>)}
                    </select>
                  )}
                </Field>
                <Field id="listing-area" label="Diện tích (m²)" required error={errors.area}>
                  {(props) => <span className="landlord-create__unit-input"><input {...props} inputMode="decimal" value={form.area} onChange={(event) => editor.update('area', event.currentTarget.value.replace(',', '.').replace(/[^\d.]/g, '').replace(/\.(?=.*\.)/g, ''))} placeholder="VD: 25" /><span aria-hidden="true">m²</span></span>}
                </Field>
              </div>
              <p className="landlord-create__hint">Loại phòng được lưu ở dòng đầu phần mô tả.</p>
              <p className="landlord-create__availability">Tình trạng: {availabilityLabel(editor.version?.availability)}</p>
              <p className="landlord-create__hint">* Thông tin bắt buộc</p>
            </Section>

            <Section title="2. Địa chỉ phòng">
              <Field id="listing-province" label="Tỉnh / Thành phố" required error={errors.province}>
                {(props) => <input {...props} value={form.province} maxLength={200} onChange={(event) => editor.update('province', event.currentTarget.value)} placeholder="Tỉnh / Thành phố" autoComplete="address-level1" />}
              </Field>
              <Field id="listing-address" label="Địa chỉ cụ thể" required error={errors.address}>
                {(props) => <input {...props} value={form.address} maxLength={200} onChange={(event) => editor.update('address', event.currentTarget.value)} placeholder="Địa chỉ cụ thể, số nhà, đường..." autoComplete="street-address" />}
              </Field>
            </Section>

            <Section title="3. Chi phí thuê phòng">
              <div className="landlord-create__field-grid">
                <Field id="listing-rent" label="Giá thuê / tháng" required error={errors.rent}>
                  {(props) => <input {...props} inputMode="numeric" value={formatMoneyInput(form.rent)} onChange={(event) => editor.update('rent', event.currentTarget.value.replace(/\D/g, ''))} placeholder="VD: 2.000.000đ" />}
                </Field>
                <Field id="listing-deposit" label="Tiền đặt cọc" error={errors.deposit}>
                  {(props) => <input {...props} inputMode="numeric" value={formatMoneyInput(form.deposit)} onChange={(event) => editor.update('deposit', event.currentTarget.value.replace(/\D/g, ''))} placeholder="VD: 2.000.000đ" />}
                </Field>
              </div>
              <p className="landlord-create__hint">Điện, nước và các phí khác có thể ghi trong phần mô tả.</p>
            </Section>
          </fieldset>

          <Section title="4. Hình ảnh phòng">
            <input ref={fileInput} className="landlord-create__visually-hidden" type="file" accept="image/jpeg,image/png" multiple onChange={onFilesSelected} aria-label="Chọn ảnh phòng" tabIndex={-1} />
            <div className="landlord-create__image-grid">
              <button className="landlord-create__add-image" type="button" onClick={() => fileInput.current?.click()} disabled={!canAddPhotos || working} aria-label="Thêm ảnh phòng">
                <ImagePlus aria-hidden="true" /><span>Thêm ảnh</span>
              </button>
              {queue.map((item, index) => (
                <figure className={`landlord-create__image-preview is-${item.status}`} key={item.id}>
                  {previews[item.id] ? <img src={previews[item.id]} alt={`Ảnh phòng ${index + 1}`} /> : <span className="landlord-create__image-placeholder" aria-hidden="true" />}
                  <figcaption>{{ pending: 'Đang chờ', uploading: 'Đang tải lên…', uploaded: 'Đã tải lên', failed: 'Lỗi' }[item.status]}</figcaption>
                  {!readOnly && !working && item.status !== 'uploading' && <button type="button" onClick={() => editor.removeImage(item.id)} aria-label={`Xóa ảnh ${index + 1}`}><X aria-hidden="true" /></button>}
                </figure>
              ))}
            </div>
            <ul className="landlord-create__image-errors" aria-label="Lỗi tải ảnh">
              {queue.filter((item) => item.status === 'failed').map((item) => <li key={item.id} className="landlord-create__error">Ảnh {queue.indexOf(item) + 1}: {item.error}</li>)}
              {editor.imageMessages.map((text) => <li key={text} className="landlord-create__error">{text}</li>)}
            </ul>
            {editor.uploadsNeedRetry && <button className="sn-button sn-button--secondary" type="button" onClick={editor.retryUploads}><RotateCw aria-hidden="true" /> Thử lại</button>}
            {editor.mediaDisabled
              ? <p className="landlord-create__hint" role="note">{editor.mediaNote}</p>
              : <p className="landlord-create__hint">JPEG hoặc PNG, tối đa 5 MB mỗi ảnh, tối đa {MAX_IMAGES} ảnh. Thêm ảnh sẽ lưu nháp trước.</p>}
          </Section>

          <fieldset className="landlord-create__fieldset" disabled={readOnly || working}>
            <label className="landlord-create__description">
              <span>Mô tả phòng</span>
              <textarea value={form.description} onChange={(event) => editor.update('description', event.currentTarget.value)} placeholder="Nhập tiện ích, nội thất và thông tin khác..." rows={2} />
            </label>

            <Section title="5. Tiện ích phòng">
              <p className="landlord-create__hint">Chọn những tiện ích hiện có</p>
              <div className="landlord-create__amenities">
                {amenities.map((amenity) => {
                  const checked = form.amenities.includes(amenity)
                  return <label className={`landlord-create__amenity${checked ? ' is-selected' : ''}`} key={amenity}>
                    <input type="checkbox" checked={checked} onChange={() => editor.update('amenities', checked ? form.amenities.filter((item) => item !== amenity) : [...form.amenities, amenity])} />
                    <span className="landlord-create__checkbox" aria-hidden="true">{checked && <Check />}</span>
                    <span>{amenity}</span>
                  </label>
                })}
              </div>
            </Section>

            <label className={`landlord-create__declaration${errors.declaration ? ' has-error' : ''}`}>
              <input id="listing-declaration" type="checkbox" checked={editor.declaration} onChange={(event) => editor.updateDeclaration(event.currentTarget.checked)} aria-invalid={Boolean(errors.declaration)} aria-describedby={errors.declaration ? 'listing-declaration-error' : undefined} />
              <span className="landlord-create__checkbox" aria-hidden="true">{editor.declaration && <Check />}</span>
              <span>Tôi xác nhận thông tin đăng tải là chính xác và đồng ý gửi Admin kiểm duyệt. (Chỉ cần khi gửi duyệt.)</span>
            </label>
            {errors.declaration && <p className="landlord-create__error" id="listing-declaration-error">{errors.declaration}</p>}
          </fieldset>

          {/* The live region is always present, so each new result is announced. */}
          <div role="status">{editor.notice?.tone === 'ok' && <p className="landlord-create__message">{editor.notice.text}</p>}</div>
          <div role="alert">{editor.notice?.tone === 'error' && <p className="landlord-create__message is-error">{editor.notice.text}</p>}</div>
          {readOnly && <button className="sn-button sn-button--secondary" type="button" onClick={editor.startNew}>Tạo tin mới</button>}
        </div>

        <footer className="landlord-create__actions">
          <button className="sn-button sn-button--secondary" type="button" onClick={() => navigate('rooms')}><ArrowLeft aria-hidden="true" /> Quay lại</button>
          <button className="sn-button sn-button--secondary" type="submit" disabled={readOnly || working}>{editor.busy === 'save' ? 'Đang lưu…' : 'Lưu nháp'}</button>
          <button className="sn-button sn-button--primary" type="button" disabled={readOnly || working || editor.uploading} onClick={() => void editor.submit()}>{editor.busy === 'submit' ? 'Đang gửi…' : 'Gửi duyệt'}</button>
        </footer>
      </form>

      <LandlordNavigation activeDestination={activeDestination} onNavigate={navigate} />
    </main>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <section className="landlord-create__section"><h2>{title}</h2>{children}</section>
}

/** A labelled control; its error sits outside the label and is tied to the control with aria-describedby. */
function Field({ id, label, required = false, error, children }: { id: string; label: string; required?: boolean; error?: FormErrors[keyof FormErrors]; children: (props: { id: string; 'aria-invalid': boolean; 'aria-describedby'?: string; 'aria-required'?: boolean }) => ReactNode }) {
  return (
    <div className="landlord-create__field">
      <label htmlFor={id}>{label}{required && <b aria-hidden="true"> *</b>}</label>
      {children({ id, 'aria-invalid': Boolean(error), 'aria-describedby': error ? `${id}-error` : undefined, 'aria-required': required || undefined })}
      {error && <p className="landlord-create__error" id={`${id}-error`}>{error}</p>}
    </div>
  )
}

function formatMoneyInput(value: string) {
  return value ? new Intl.NumberFormat('vi-VN').format(Number(value)) : ''
}
