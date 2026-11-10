import { useEffect, useRef, useState } from 'react'
import type { ChangeEvent, FormEvent, ReactNode } from 'react'
import SafeNestBrand from '../../components/SafeNestBrand'
import LandlordNavigation from './LandlordNavigation'
import type { LandlordNavigationDestination } from './types'
import './create-listing.css'

type ListingAmenity = 'Wi-Fi' | 'Máy lạnh' | 'Chỗ để xe' | 'Máy giặt' | 'Nhà vệ sinh riêng' | 'Giờ giấc tự do'
type FormField = 'title' | 'roomType' | 'area' | 'provinceCity' | 'address' | 'rent' | 'deposit' | 'declaration'
type FormErrors = Partial<Record<FormField, string>>

interface ListingDraft {
  title: string
  roomType: string
  area: string
  provinceCity: string
  address: string
  rent: string
  deposit: string
  description: string
  amenities: ListingAmenity[]
  declaration: boolean
}

interface LocalImage {
  id: string
  name: string
  previewUrl: string
}

interface CreateListingScreenProps {
  activeDestination: LandlordNavigationDestination
  onNavigate: (destination: LandlordNavigationDestination) => void
}

const initialDraft: ListingDraft = {
  title: '', roomType: '', area: '', provinceCity: '', address: '', rent: '', deposit: '',
  description: '', amenities: [], declaration: false,
}

const amenities: ListingAmenity[] = ['Wi-Fi', 'Máy lạnh', 'Chỗ để xe', 'Máy giặt', 'Nhà vệ sinh riêng', 'Giờ giấc tự do']
const roomTypes = ['Phòng trọ', 'Căn hộ', 'Nhà nguyên căn']

export default function CreateListingScreen({ activeDestination, onNavigate }: CreateListingScreenProps) {
  const [draft, setDraft] = useState<ListingDraft>(initialDraft)
  const [errors, setErrors] = useState<FormErrors>({})
  const [message, setMessage] = useState('')
  const [imageError, setImageError] = useState('')
  const [images, setImages] = useState<LocalImage[]>([])
  const imageUrls = useRef(new Set<string>())
  const fileInput = useRef<HTMLInputElement>(null)
  const isDirty = draft.title.trim() !== '' || draft.roomType !== '' || draft.area !== '' || draft.provinceCity !== '' || draft.address !== '' || draft.rent !== '' || draft.deposit !== '' || draft.description.trim() !== '' || draft.amenities.length > 0 || draft.declaration || images.length > 0

  useEffect(() => {
    if (!isDirty) return
    function warnBeforeUnload(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warnBeforeUnload)
    return () => window.removeEventListener('beforeunload', warnBeforeUnload)
  }, [isDirty])

  function update<K extends keyof ListingDraft>(field: K, value: ListingDraft[K]) {
    setDraft((current) => ({ ...current, [field]: value }))
    setErrors((current) => ({ ...current, [field]: undefined }))
    setMessage('')
  }

  function navigate(destination: LandlordNavigationDestination) {
    if (destination === activeDestination) return
    if (isDirty && !window.confirm('Bạn có thay đổi chưa lưu. Rời khỏi màn hình này sẽ bỏ bản nháp hiện tại. Bạn có muốn tiếp tục?')) return
    onNavigate(destination)
  }

  function validate(): FormErrors {
    const next: FormErrors = {}
    if (!draft.title.trim()) next.title = 'Vui lòng nhập tên tin đăng.'
    if (!draft.roomType) next.roomType = 'Vui lòng chọn loại phòng.'
    if (!draft.area.trim() || !Number.isFinite(Number(draft.area)) || Number(draft.area) <= 0) next.area = 'Nhập diện tích lớn hơn 0 m².'
    if (!draft.rent || !Number.isSafeInteger(Number(draft.rent)) || Number(draft.rent) <= 0) next.rent = 'Nhập giá thuê hợp lệ lớn hơn 0 đồng.'
    if (draft.deposit && (!Number.isSafeInteger(Number(draft.deposit)) || Number(draft.deposit) < 0)) next.deposit = 'Tiền đặt cọc phải là số nguyên không âm.'
    if (!draft.declaration) next.declaration = 'Vui lòng xác nhận thông tin trước khi tiếp tục.'
    return next
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const nextErrors = validate()
    setErrors(nextErrors)
    if (Object.keys(nextErrors).length) {
      setMessage('Vui lòng kiểm tra các mục được đánh dấu.')
      document.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
      return
    }
    setMessage('Biểu mẫu đã qua kiểm tra trên thiết bị. Chức năng gửi Admin chưa được kết nối; chưa có tin đăng nào được tạo hoặc gửi đi.')
  }

  function onFilesSelected(event: ChangeEvent<HTMLInputElement>) {
    const selected = Array.from(event.currentTarget.files ?? [])
    event.currentTarget.value = ''
    if (!selected.length) return
    const invalid = selected.find((file) => !file.type.startsWith('image/'))
    if (invalid) {
      setImageError('Chỉ chọn tệp hình ảnh. Quy định định dạng và dung lượng tối đa cần được xác nhận trước khi tích hợp tải lên.')
      return
    }
    setImageError('')
    const next = selected.map((file) => {
      const previewUrl = URL.createObjectURL(file)
      imageUrls.current.add(previewUrl)
      return { id: crypto.randomUUID(), name: file.name, previewUrl }
    })
    setImages((current) => [...current, ...next])
  }

  function removeImage(id: string) {
    setImages((current) => {
      const removed = current.find((image) => image.id === id)
      if (removed) {
        URL.revokeObjectURL(removed.previewUrl)
        imageUrls.current.delete(removed.previewUrl)
      }
      return current.filter((image) => image.id !== id)
    })
  }

  // Release browser-created previews when this screen leaves the tree.
  useEffect(() => () => imageUrls.current.forEach((url) => URL.revokeObjectURL(url)), [])

  return (
    <main className="safe-room landlord-create" aria-label="Đăng tin cho thuê">
      <header className="landlord-create__header safenest-centered-header">
        <SafeNestBrand />
        <h1>Đăng tin cho thuê</h1>
      </header>

      <form className="landlord-create__form" onSubmit={submit} noValidate>
        <div className="landlord-create__scroll">
          <Section title="1. Thông tin phòng">
            <Field label="Tên tin đăng" required error={errors.title}>
              <input value={draft.title} onChange={(event) => update('title', event.currentTarget.value)} placeholder="VD: Phòng trọ gần Đại học Bách Khoa" aria-invalid={Boolean(errors.title)} />
            </Field>
            <div className="landlord-create__field-grid">
              <Field label="Loại phòng" required error={errors.roomType}>
                <select value={draft.roomType} onChange={(event) => update('roomType', event.currentTarget.value)} aria-invalid={Boolean(errors.roomType)}>
                  <option value="">Chọn loại phòng</option>
                  {roomTypes.map((roomType) => <option key={roomType} value={roomType}>{roomType}</option>)}
                </select>
              </Field>
              <Field label="Diện tích" required error={errors.area}>
                <span className="landlord-create__unit-input"><input inputMode="decimal" value={draft.area} onChange={(event) => update('area', event.currentTarget.value.replace(',', '.').replace(/[^\d.]/g, '').replace(/\.(?=.*\.)/g, ''))} placeholder="VD: 25" aria-invalid={Boolean(errors.area)} /><span>m²</span></span>
              </Field>
            </div>
            <p className="landlord-create__hint">* Thông tin bắt buộc</p>
          </Section>

          <Section title="2. Địa chỉ phòng">
            <Field label="Tỉnh / Thành phố">
              <input value={draft.provinceCity} onChange={(event) => update('provinceCity', event.currentTarget.value)} placeholder="Tỉnh / Thành phố" autoComplete="address-level1" />
            </Field>
            <Field label="Địa chỉ cụ thể">
              <input value={draft.address} onChange={(event) => update('address', event.currentTarget.value)} placeholder="Địa chỉ cụ thể, số nhà, đường..." autoComplete="street-address" />
            </Field>
          </Section>

          <Section title="3. Chi phí thuê phòng">
            <div className="landlord-create__field-grid">
              <Field label="Giá thuê / tháng" required error={errors.rent}>
                <input inputMode="numeric" value={formatMoneyInput(draft.rent)} onChange={(event) => update('rent', event.currentTarget.value.replace(/\D/g, ''))} placeholder="VD: 2.000.000đ" aria-invalid={Boolean(errors.rent)} />
              </Field>
              <Field label="Tiền đặt cọc" error={errors.deposit}>
                <input inputMode="numeric" value={formatMoneyInput(draft.deposit)} onChange={(event) => update('deposit', event.currentTarget.value.replace(/\D/g, ''))} placeholder="VD: 2.000.000đ" aria-invalid={Boolean(errors.deposit)} />
              </Field>
            </div>
            <p className="landlord-create__hint">Điện: Theo giá nhà nước / Giá riêng<br />Nước và phí khác: Nhập mức phí cụ thể</p>
          </Section>

          <Section title="4. Hình ảnh phòng">
            <input ref={fileInput} className="landlord-create__visually-hidden" type="file" accept="image/*" multiple onChange={onFilesSelected} aria-label="Chọn ảnh phòng" />
            <div className="landlord-create__image-grid">
              <button className="landlord-create__add-image" type="button" onClick={() => fileInput.current?.click()} aria-label="Thêm ảnh phòng">
                <AddIcon /><span>Thêm ảnh</span>
              </button>
              {images.map((image) => (
                <figure className="landlord-create__image-preview" key={image.id}>
                  <img src={image.previewUrl} alt={`Ảnh phòng đã chọn: ${image.name}`} />
                  <button type="button" onClick={() => removeImage(image.id)} aria-label={`Xóa ảnh ${image.name}`}>×</button>
                </figure>
              ))}
            </div>
            {imageError && <p className="landlord-create__error" role="alert">{imageError}</p>}
            <p className="landlord-create__hint">Ảnh chỉ được xem trước trên thiết bị, chưa tải lên máy chủ.</p>
          </Section>

          <label className="landlord-create__description">
            <span>Mô tả phòng</span>
            <textarea value={draft.description} onChange={(event) => update('description', event.currentTarget.value)} placeholder="Nhập tiện ích, nội thất và thông tin khác..." rows={2} />
          </label>

          <Section title="5. Tiện ích phòng">
            <p className="landlord-create__hint">Chọn những tiện ích hiện có</p>
            <div className="landlord-create__amenities">
              {amenities.map((amenity) => {
                const checked = draft.amenities.includes(amenity)
                return <label className={`landlord-create__amenity${checked ? ' is-selected' : ''}`} key={amenity}>
                  <input type="checkbox" checked={checked} onChange={() => update('amenities', checked ? draft.amenities.filter((item) => item !== amenity) : [...draft.amenities, amenity])} />
                  <span className="landlord-create__checkbox" aria-hidden="true">{checked ? '✓' : ''}</span>
                  <span>{amenity}</span>
                </label>
              })}
            </div>
          </Section>

          <label className={`landlord-create__declaration${errors.declaration ? ' has-error' : ''}`}>
            <input type="checkbox" checked={draft.declaration} onChange={(event) => update('declaration', event.currentTarget.checked)} aria-invalid={Boolean(errors.declaration)} />
            <span className="landlord-create__checkbox" aria-hidden="true">{draft.declaration ? '✓' : ''}</span>
            <span>Tôi xác nhận thông tin đăng tải là chính xác<br className="landlord-create__desktop-break" /> và đồng ý gửi Admin kiểm duyệt.</span>
          </label>
          {errors.declaration && <p className="landlord-create__error" role="alert">{errors.declaration}</p>}
          {message && <p className={`landlord-create__message${Object.keys(errors).length ? ' is-error' : ''}`} role="status">{message}</p>}
        </div>

        <footer className="landlord-create__actions">
          <button className="landlord-create__back" type="button" onClick={() => navigate('home')}><span aria-hidden="true">←</span> Quay lại</button>
          <button className="landlord-create__submit" type="submit">Gửi Admin duyệt</button>
        </footer>
      </form>

      <LandlordNavigation activeDestination={activeDestination} onNavigate={navigate} />
    </main>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <section className="landlord-create__section"><h2>{title}</h2>{children}</section>
}

function Field({ label, required = false, error, children }: { label: string; required?: boolean; error?: string; children: ReactNode }) {
  return <label className="landlord-create__field"><span>{label}{required && <b aria-hidden="true"> *</b>}</span>{children}{error && <small className="landlord-create__error" role="alert">{error}</small>}</label>
}

function formatMoneyInput(value: string) {
  return value ? new Intl.NumberFormat('vi-VN').format(Number(value)) : ''
}

function AddIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 7v10M7 12h10" /></svg> }
