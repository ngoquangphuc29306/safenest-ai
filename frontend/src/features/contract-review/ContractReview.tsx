import { useEffect, useLayoutEffect, useRef, type ChangeEvent, type DragEvent, type ReactNode } from 'react'
import { ArrowLeft, ArrowRight, Camera, Eye, FileText, Image as ImageIcon, Info, Upload, X } from 'lucide-react'
import safeNestLogo from '../../assets/Container.svg'
import { DataNotice } from './pages/DataNotice.tsx'
import { PageList } from './pages/PageList.tsx'
import { START_BLOCK_TEXT, PREPARE_SETTLING_TEXT, UNSUPPORTED_MULTI_PAGE_TEXT } from './pages/pageMessages'
import type { MultiPageControls, StartBlock } from './pages/types'
import './contract-review.css'

const MAX_FILE_SIZE = 20 * 1024 * 1024
const ACCEPTED_TYPES = new Set(['application/pdf', 'image/jpeg', 'image/png'])
const ACCEPTED_EXTENSIONS = /\.(pdf|jpe?g|png)$/i
/** Taps on Stop/Cancel within this time after the button appeared are ignored (see unlessJustShown). */
const EARLY_TAP_MS = 600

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

interface ContractReviewProps {
  onBack: () => void
  selectedFile: File | null
  onSelectedFileChange: (file: File | null) => void
  validationMessage: string
  onValidationMessageChange: (message: string) => void
  devPreviewControls?: ReactNode
  /**
   * Present only in the real (signed-in, non-preview) flow: enables the start button and reports progress/errors.
   * `onCancel` is set only while the network upload can still be stopped (before a review is requested).
   */
  liveStart?: LiveStart
  /** Real flow only: the multi-page photo input. Absent in the dev preview, which keeps the single camera button. */
  multi?: MultiPageControls
}

interface LiveStart {
  busy: boolean
  message: string
  isError: boolean
  onStart: () => void
  onCancel?: () => void
  /** Shown under the error (multi-page uploads only). */
  errorNote?: string
  /** Data-processing acknowledgement required before every upload (D-2). */
  acknowledged: boolean
  onAcknowledgedChange: (value: boolean) => void
  /** Why the last start attempt was refused, while it still applies. */
  blockReason?: StartBlock
  /** A cancelled PDF preparation is still winding down: nothing can be started or edited yet. */
  settling: boolean
  /** Set only while the multi-page PDF is being prepared (before any upload). */
  onCancelPrepare?: () => void
}

export default function ContractReview({
  onBack,
  selectedFile,
  onSelectedFileChange,
  validationMessage,
  onValidationMessageChange,
  devPreviewControls,
  liveStart,
  multi,
}: ContractReviewProps) {
  const busy = liveStart?.busy ?? false
  const locked = busy || (liveStart?.settling ?? false)
  const cancellable = liveStart?.onCancel !== undefined
  const preparing = liveStart?.onCancelPrepare !== undefined
  const hasPages = (multi?.pages.length ?? 0) > 0
  // Keyboard focus must not fall back to the page while the controls change under it. The start button stays focusable while
  // busy (aria-disabled, clicks ignored); "Hủy tải lên" takes focus when it appears after a start, and when it unmounts while
  // focused (tapped, or the upload finished and the review is being created) focus returns to the start button.
  const startRef = useRef<HTMLButtonElement>(null)
  const cancelRef = useRef<HTMLButtonElement>(null)
  const stopRef = useRef<HTMLButtonElement>(null)
  const focusCancelNext = useRef(false)
  const wasCancellable = useRef(cancellable)
  useEffect(() => {
    if (cancellable && focusCancelNext.current) { cancelRef.current?.focus(); focusCancelNext.current = false }
    const focusLost = document.activeElement === null || document.activeElement === document.body
    if (wasCancellable.current && !cancellable && focusLost) startRef.current?.focus()
    wasCancellable.current = cancellable
  }, [cancellable])
  // "Dừng tạo PDF" takes focus while the PDF is prepared; if no upload follows (stopped or failed) focus returns to start.
  const wasPreparing = useRef(preparing)
  useEffect(() => {
    if (preparing && !wasPreparing.current) stopRef.current?.focus()
    else if (!preparing && wasPreparing.current && !cancellable) startRef.current?.focus()
    wasPreparing.current = preparing
  }, [preparing, cancellable])
  // A tap that lands on Stop/Cancel right after it appeared was meant for what was there before (a double tap on Start, a layout
  // shift). Stamped in a layout effect, i.e. before the browser can deliver any event to the new button.
  const stopShownAt = useRef(0)
  const stopKind = preparing ? 'prepare' : cancellable ? 'upload' : ''
  useLayoutEffect(() => { if (stopKind) stopShownAt.current = performance.now() }, [stopKind])
  const unlessJustShown = (action: () => void) => () => { if (performance.now() - stopShownAt.current >= EARLY_TAP_MS) action() }

  // The object URL exists only while the preview tab opens: nothing to keep in state or to reset in an effect.
  function previewFile() {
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
    if (busy) return
    const file = event.dataTransfer.files[0]
    if (file) acceptFile(file)
  }

  function removeFile() {
    onSelectedFileChange(null)
    onValidationMessageChange('')
  }

  const status = liveStart
    ? (liveStart.isError ? '' : liveStart.message || (selectedFile || hasPages ? 'Tệp sẽ được tải lên bảo mật khi bạn bắt đầu rà soát.' : 'Chọn một tệp hợp đồng để bắt đầu.'))
    : selectedFile
      ? 'Tệp hiện chỉ được chọn trên thiết bị. Upload và rà soát thật chưa khả dụng trong bản xem trước này.'
      : 'Cần tích hợp đăng nhập và dịch vụ upload/rà soát trước khi có thể bắt đầu.'
  const retry = liveStart?.isError === true && (selectedFile !== null || hasPages)
  const blockText = liveStart?.blockReason && liveStart.blockReason !== 'nothing-selected' ? START_BLOCK_TEXT[liveStart.blockReason] : ''

  return (
    <main className="contract-review" aria-label="Rà soát hợp đồng bằng AI">
      <header className="contract-review__header">
        <button className="contract-review__back" type="button" onClick={onBack} aria-label="Quay lại SafeRoom">
          <ArrowLeft aria-hidden="true" />
        </button>
        <div className="contract-review__brand" role="img" aria-label="SafeNest AI">
          <img className="contract-review__logo" src={safeNestLogo} alt="" />
        </div>
        <span className="contract-review__header-spacer" aria-hidden="true" />
      </header>

      {devPreviewControls}

      <section className="contract-review__intro" aria-labelledby="contract-review-title">
        <h1 id="contract-review-title">Rà soát hợp đồng bằng AI</h1>
        <p>AI hỗ trợ đọc hợp đồng, phát hiện điểm cần chú ý và gợi ý những câu hỏi cần làm rõ.</p>
        <p className="contract-review__disclaimer" role="note">
          <Info aria-hidden="true" />
          <span>Kết quả do AI hỗ trợ tạo ra, có thể chưa đầy đủ hoặc chính xác và không thay thế tư vấn pháp lý chuyên nghiệp.</span>
        </p>
      </section>

      <section
        className={`contract-review__upload${selectedFile ? ' contract-review__upload--compact' : ''}`}
        aria-labelledby="contract-review-upload-title"
        aria-describedby="contract-review-formats"
        onDragOver={(event) => event.preventDefault()}
        onDrop={dropFile}
      >
        <span className="contract-review__upload-icon" aria-hidden="true"><Upload /></span>
        <h2 id="contract-review-upload-title">Chọn hợp đồng cần rà soát</h2>
        <p id="contract-review-formats">PDF, JPG hoặc PNG · tối đa 20 MiB. Kéo thả tệp vào đây hoặc chọn từ thiết bị.</p>
        <div className="contract-review__upload-actions">
          <label className="contract-review__pick-file" aria-disabled={busy || undefined}>
            <input type="file" accept="application/pdf,image/jpeg,image/png,.pdf,.jpg,.jpeg,.png" onChange={selectFile} disabled={busy} />
            <FileText aria-hidden="true" /> {selectedFile ? 'Chọn tệp khác' : 'Chọn tệp'}
          </label>
          {/* D-1: with multi-page support the camera entry is "Chụp từng trang" in the page list below. */}
          {!multi?.supported && (
            <label className="contract-review__scan-file" aria-disabled={busy || undefined}>
              <input type="file" accept="image/jpeg,image/png" capture="environment" onChange={selectFile} disabled={busy} />
              <Camera aria-hidden="true" /> Chụp ảnh
            </label>
          )}
        </div>
        {multi && !multi.supported && <p>{UNSUPPORTED_MULTI_PAGE_TEXT}</p>}
        {validationMessage && <p className="contract-review__validation" role="alert">{validationMessage}</p>}
      </section>

      {selectedFile && (
        <section className="contract-review__selected" aria-label="Tệp đã chọn">
          <span className="contract-review__file-icon" aria-hidden="true">
            {selectedFile.type.startsWith('image/') ? <ImageIcon /> : <FileText />}
          </span>
          <div className="contract-review__file-details">
            <strong>{selectedFile.name}</strong>
            <span>{formatFileSize(selectedFile.size)} · {liveStart ? 'Tải lên bảo mật khi bắt đầu' : 'Chỉ lưu trên thiết bị'}</span>
          </div>
          <button className="contract-review__remove" type="button" onClick={removeFile} disabled={busy} aria-label="Xóa tệp đã chọn">
            <X aria-hidden="true" />
          </button>
          <button className="contract-review__preview" type="button" onClick={previewFile} aria-label="Xem trước tệp đã chọn">
            <Eye aria-hidden="true" /> Xem trước
          </button>
        </section>
      )}

      {multi?.supported && <PageList controls={multi} disabled={locked} />}
      {liveStart && <DataNotice checked={liveStart.acknowledged} onChange={liveStart.onAcknowledgedChange} disabled={locked} />}

      <div className="contract-review__bottom">
        {/* Always mounted, so a changed message is announced (a region inserted together with its text often is not). */}
        <p className="contract-review__notice" role="status" hidden={!status}>{status}</p>
        {liveStart?.isError && <p className="contract-review__notice contract-review__notice--error" role="alert">{liveStart.message}</p>}
        {liveStart?.isError && liveStart.errorNote && <p className="contract-review__notice">{liveStart.errorNote}</p>}
        {blockText && <p className="contract-review__notice contract-review__notice--error" role="alert">{blockText}</p>}
        {/* Above Start, never in its place: the bar is anchored to the bottom, so a row below Start would push Start up and put
            Stop/Cancel exactly where a quick second tap on Start lands. */}
        {(liveStart?.onCancelPrepare || liveStart?.onCancel) && (
          <div className="contract-review__stop-row">
            {liveStart.onCancelPrepare && (
              <button ref={stopRef} className="contract-review__cancel" type="button" onClick={unlessJustShown(liveStart.onCancelPrepare)}>Dừng tạo PDF</button>
            )}
            {liveStart.onCancel && (
              <button ref={cancelRef} className="contract-review__cancel" type="button" onClick={unlessJustShown(liveStart.onCancel)}>Hủy tải lên</button>
            )}
          </div>
        )}
        {/* `disabled` only for the missing source or acknowledgement; busy keeps aria-disabled so focus is not lost. */}
        <button ref={startRef} className="contract-review__start" type="button"
          disabled={liveStart ? (!selectedFile && !hasPages) || !liveStart.acknowledged : true}
          aria-disabled={locked || undefined} aria-busy={locked}
          onClick={() => { if (locked) return; focusCancelNext.current = true; liveStart?.onStart() }}>
          {liveStart?.settling ? PREPARE_SETTLING_TEXT : busy ? 'Đang xử lý…' : retry ? 'Thử lại' : 'Bắt đầu rà soát'}
          {!locked && <ArrowRight aria-hidden="true" />}
        </button>
      </div>
    </main>
  )
}
