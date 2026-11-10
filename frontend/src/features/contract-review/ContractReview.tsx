import type { ChangeEvent, DragEvent, MouseEvent, ReactNode } from 'react'
import safeNestLogo from '../../assets/Container.svg'
import './contract-review.css'

const MAX_FILE_SIZE = 20 * 1024 * 1024
const ACCEPTED_TYPES = new Set(['application/pdf', 'image/jpeg', 'image/png'])
const ACCEPTED_EXTENSIONS = /\.(pdf|jpe?g|png)$/i

function formatFileSize(size: number): string {
  return size < 1024 * 1024
    ? `${Math.max(1, Math.round(size / 1024))} KB`
    : `${(size / (1024 * 1024)).toFixed(1)} MB`
}

function validateFile(file: File): string | undefined {
  if (!ACCEPTED_TYPES.has(file.type) && !ACCEPTED_EXTENSIONS.test(file.name)) {
    return 'Vui lòng chọn tệp PDF, JPG hoặc PNG.'
  }
  if (file.size === 0) return 'Tệp đang trống. Vui lòng chọn tệp khác.'
  if (file.size > MAX_FILE_SIZE) return 'Tệp vượt quá giới hạn 20 MiB.'
  return undefined
}

function FileGlyph({ image }: { image: boolean }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      {image ? (
        <><rect x="4" y="3" width="16" height="18" rx="2" /><circle cx="9" cy="9" r="1.5" /><path d="m5 17 5-5 3 3 2-2 4 4" /></>
      ) : (
        <><path d="M6 2.5h8l5 5V21H6a2 2 0 0 1-2-2V4.5a2 2 0 0 1 2-2Z" /><path d="M14 3v5h5M8 13h8M8 17h6" /></>
      )}
    </svg>
  )
}

interface ContractReviewProps {
  onBack: () => void
  selectedFile: File | null
  onSelectedFileChange: (file: File | null) => void
  validationMessage: string
  onValidationMessageChange: (message: string) => void
  devPreviewControls?: ReactNode
  /** Present only in the real (signed-in, non-preview) flow: enables the start button and reports progress/errors. */
  liveStart?: { busy: boolean; message: string; isError: boolean; onStart: () => void }
}

export default function ContractReview({
  onBack,
  selectedFile,
  onSelectedFileChange,
  validationMessage,
  onValidationMessageChange,
  devPreviewControls,
  liveStart,
}: ContractReviewProps) {
  // The object URL exists only while the preview tab opens: nothing to keep in state or to reset in an effect.
  function previewFile(event: MouseEvent<HTMLAnchorElement>) {
    event.preventDefault()
    if (!selectedFile) return
    const url = URL.createObjectURL(selectedFile)
    window.open(url, '_blank', 'noopener,noreferrer')
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
  }

  function selectFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (!file) return
    acceptFile(file)
  }

  function acceptFile(file: File) {
    const error = validateFile(file)
    if (error) {
      onSelectedFileChange(null)
      onValidationMessageChange(error)
      return
    }
    onValidationMessageChange('')
    onSelectedFileChange(file)
  }

  function dropFile(event: DragEvent<HTMLElement>) {
    event.preventDefault()
    const file = event.dataTransfer.files[0]
    if (file) acceptFile(file)
  }

  function removeFile() {
    onSelectedFileChange(null)
    onValidationMessageChange('')
  }

  return (
    <main className="contract-review" aria-label="Rà soát hợp đồng bằng AI">
      <header className="contract-review__header">
        <button className="contract-review__back" type="button" onClick={onBack} aria-label="Quay lại SafeRoom">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5m7 7-7-7 7-7" /></svg>
        </button>
        <div className="contract-review__brand" role="img" aria-label="SafeNest AI">
          <img className="contract-review__logo" src={safeNestLogo} alt="" />
        </div>
        <span className="contract-review__header-spacer" aria-hidden="true" />
      </header>

      {devPreviewControls}

      <section className="contract-review__intro" aria-labelledby="contract-review-title">
        <span className="contract-review__badge"><span aria-hidden="true">●</span> Hỗ trợ bởi AI</span>
        <h1 id="contract-review-title">Rà soát hợp đồng bằng AI</h1>
        <p>AI hỗ trợ đọc hợp đồng, phát hiện điểm cần chú ý và gợi ý những câu hỏi cần làm rõ.</p>
        <p role="note" style={{ marginTop: 6 }}>Kết quả do AI hỗ trợ tạo ra, có thể chưa đầy đủ hoặc chính xác và không thay thế tư vấn pháp lý chuyên nghiệp.</p>
        <div className="contract-review__formats">
          <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6" /><path d="M8 4v4l3 2" /></svg>
          Hỗ trợ định dạng PDF, JPG, PNG · Tối đa 20 MiB
        </div>
      </section>

      <section
        className="contract-review__upload"
        aria-label="Chọn hợp đồng"
        onDragOver={(event) => event.preventDefault()}
        onDrop={dropFile}
      >
        <div className="contract-review__upload-icon" aria-hidden="true">
          <svg viewBox="0 0 32 32"><path d="M7 8V5h6M25 8V5h-6M7 24v3h6m12-3v3h-6M11 9h10v14H11zM14 12h4m-4 3h4m-4 3h4" /></svg>
        </div>
        <h2>Kéo thả tệp hoặc chọn tải lên</h2>
        <p>Chọn tệp hợp đồng thuê trọ cần đọc</p>
        <div className="contract-review__upload-actions">
          <label className="contract-review__pick-file">
            <input type="file" accept="application/pdf,image/jpeg,image/png,.pdf,.jpg,.jpeg,.png" onChange={selectFile} />
            <FileGlyph image={false} /> Chọn tệp
          </label>
          <label className="contract-review__scan-file">
            <input type="file" accept="image/jpeg,image/png" capture="environment" onChange={selectFile} />
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h3l1.5-2h7L17 7h3v12H4z" /><circle cx="12" cy="13" r="3.5" /></svg>
            Chụp scan
          </label>
        </div>
        {validationMessage && <p className="contract-review__validation" role="alert">{validationMessage}</p>}
      </section>

      {selectedFile && (
        <section className="contract-review__selected" aria-label="Tệp đã chọn">
          <span className="contract-review__file-icon"><FileGlyph image={selectedFile.type.startsWith('image/')} /></span>
          <div className="contract-review__file-details">
            <strong title={selectedFile.name}>{selectedFile.name}</strong>
            <span>{formatFileSize(selectedFile.size)} · Chưa tải lên</span>
          </div>
          <button className="contract-review__remove" type="button" onClick={removeFile} aria-label="Xóa tệp đã chọn">×</button>
          <div className="contract-review__file-actions">
            <span className="contract-review__local-status"><span aria-hidden="true" /> {liveStart ? 'Tải lên bảo mật khi bắt đầu' : 'Chỉ lưu trên thiết bị'}</span>
            <a href="#preview" onClick={previewFile} aria-label="Xem trước tệp đã chọn">◉ Xem trước</a>
          </div>
        </section>
      )}

      <div className="contract-review__bottom">
        <p className="contract-review__notice" role={liveStart?.isError ? 'alert' : 'status'}>
          {liveStart
            ? liveStart.message || (selectedFile ? 'Tệp sẽ được tải lên bảo mật khi bạn bắt đầu rà soát.' : 'Chọn một tệp hợp đồng để bắt đầu.')
            : selectedFile
              ? 'Tệp hiện chỉ được chọn trên thiết bị. Upload và rà soát thật chưa khả dụng trong bản xem trước này.'
              : 'Cần tích hợp đăng nhập và dịch vụ upload/rà soát trước khi có thể bắt đầu.'}
        </p>
        <button className="contract-review__start" type="button" disabled={liveStart ? !selectedFile || liveStart.busy : true} aria-busy={liveStart?.busy} onClick={liveStart?.onStart}>
          {liveStart?.busy ? 'Đang xử lý…' : 'Bắt đầu rà soát'}
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14m-6-6 6 6-6 6" /></svg>
        </button>
      </div>
    </main>
  )
}
