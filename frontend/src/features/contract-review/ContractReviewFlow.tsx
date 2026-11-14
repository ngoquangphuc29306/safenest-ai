import { useEffect, useEffectEvent, useState, type ComponentType } from 'react'
import ContractReview from './ContractReview'
import { isAbortError, PageProcessingError, PdfBuildError } from './pages/errors'
import { PDF_BUILD_ERROR_TEXT, PREPARE_CANCELLED_TEXT, PROCESSING_ERROR_TEXT, UPLOAD_AMBIGUITY_NOTE } from './pages/pageMessages'
import { createPreparationGuard } from './pages/preparationGuard'
import { createCanvasRasterizer } from './pages/rasterizer'
import { shouldReleaseSources } from './pages/releaseSources'
import { resolveUploadFile } from './pages/resolveUploadFile'
import { startGate } from './pages/startGate'
import type { MultiPageControls } from './pages/types'
import { useContractPages } from './pages/useContractPages'
import LiveProcessingScreen from './ProcessingScreen'
import LiveReportScreen from './ReportScreen'
import { useLiveReview } from './useLiveReview'
import type { DevPreviewNavProps, PreviewScreenName } from './DevPreviewNav'
import type { DevReviewScenario } from './devPreviewData'
import type { ReviewResponse } from './types'
import './workflow-screens.css'

type ProcessingScreenComponent = (typeof import('./ProcessingScreen'))['default']
type ReportScreenComponent = (typeof import('./ReportScreen'))['default']
type DevData = { scenarios: DevReviewScenario[]; notice: string }

/** Puts the review id in (or takes it out of) the address bar without adding a history entry. */
function setReviewParam(reviewId: string | null) {
  const url = new URL(window.location.href)
  if (reviewId) url.searchParams.set('review', reviewId)
  else url.searchParams.delete('review')
  if (url.href !== window.location.href) window.history.replaceState(window.history.state, '', url)
}

function preparationErrorText(error: unknown): string {
  if (error instanceof PageProcessingError && error.code !== 'aborted') return PROCESSING_ERROR_TEXT[error.code]
  if (error instanceof PdfBuildError && error.code !== 'aborted') return PDF_BUILD_ERROR_TEXT[error.code]
  return PDF_BUILD_ERROR_TEXT.failed
}

/**
 * Real flow (signed in, `preview` false): upload -> create review -> poll -> real status/report screens (see useLiveReview).
 * Development preview only: the status and report screens fed by synthetic backend DTOs (nothing fetched).
 */
export default function ContractReviewFlow({ onBack, onSavePreviewReport, preview = false }: {
  /** Development preview only: enables the synthetic status/report screens. False for a real signed-in session. */
  preview?: boolean
  onBack: () => void
  onSavePreviewReport?: (review: ReviewResponse) => void
}) {
  const [screen, setScreen] = useState<PreviewScreenName>('upload')
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [validationMessage, setValidationMessage] = useState('')
  const [dev, setDev] = useState<DevData | null>(null)
  const [scenarioId, setScenarioId] = useState('v11-needs-attention')
  const [DevPreviewNav, setDevPreviewNav] = useState<ComponentType<DevPreviewNavProps> | null>(null)
  const [ProcessingScreen, setProcessingScreen] = useState<ProcessingScreenComponent | null>(null)
  const [ReportScreen, setReportScreen] = useState<ReportScreenComponent | null>(null)
  const live = useLiveReview() // real flow; used only when `preview` is false
  const [showLiveReport, setShowLiveReport] = useState(false)
  const [uploadStopped, setUploadStopped] = useState(false)
  const { resume } = live
  // Multi-page input (real flow only). The guard and rasterizer belong to this mounted flow and stay stable across renders.
  const [rasterizer] = useState(() => createCanvasRasterizer())
  const { controls, state: pagesState, cache, signature, pending } = useContractPages({ rasterizer })
  const [guard] = useState(createPreparationGuard)
  const [acknowledged, setAcknowledged] = useState(false)
  const [preparing, setPreparing] = useState<{ done: number; total: number } | null>(null)
  const [settling, setSettling] = useState(false)
  /** The last preparation's outcome when no upload followed: stopped (info) or failed (error; nothing was sent). */
  const [prepareNote, setPrepareNote] = useState<{ text: string; error: boolean } | null>(null)
  const [triedStart, setTriedStart] = useState(false)
  const pages = pagesState.pages
  const reviewIdInUrl = live.state.phase === 'review' ? live.state.review.review_id : null

  // The address bar follows the review: `?review=<id>` while one is open, nothing otherwise. Refresh or "back" reopen it from the
  // server; only the id is in the URL (never contract text, a token or the file name).
  const phase = live.state.phase
  const step = live.state.phase === 'working' ? live.state.step : null
  useEffect(() => {
    if (preview) return
    if (reviewIdInUrl) setReviewParam(reviewIdInUrl)
    else if (phase === 'error' || (phase === 'working' && step !== 'open')) setReviewParam(null) // a failed open or a new upload
  }, [preview, reviewIdInUrl, phase, step])

  // `/ai-review?review=<uuid>` reopens an existing review of the signed-in user (the backend refuses anyone else's).
  useEffect(() => {
    if (preview) return
    const wanted = new URLSearchParams(window.location.search).get('review')
    if (wanted && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(wanted)) void resume(wanted, 'Hợp đồng đã tải lên')
  }, [preview, resume])

  // Unmount (App's popstate screen change, StrictMode's mount -> cleanup -> mount): only abort, no setState.
  useEffect(() => () => guard.cancel(), [guard])

  /**
   * Drops everything that holds the contract on this device: pages (their thumbnail URLs are revoked by the queue on removal),
   * the chosen file, the prepared PDF, the acknowledgement and every note about the old attempt. Never while a retry may
   * still need the very same File object (retry identity, see useLiveReview and shouldReleaseSources).
   */
  function releaseSources() {
    controls.onClear()
    setSelectedFile(null)
    setAcknowledged(false)
    setPrepareNote(null)
    setUploadStopped(false)
    setTriedStart(false)
    setValidationMessage('')
  }
  // Once the review is terminal nothing can retry with the sources any more. Released once per transition into that state,
  // adjusted during render (react.dev "adjusting state when a prop changes"); the effect form fails set-state-in-effect.
  const releasable = shouldReleaseSources(phase, live.state.phase === 'review' ? live.state.review.status : undefined)
  const [released, setReleased] = useState(releasable)
  if (releasable !== released) {
    setReleased(releasable)
    if (releasable) releaseSources()
  }
  // A prepared PDF belongs to one exact page list: after an edit the slot is stale (up to 20 MiB) and is dropped at once.
  useEffect(() => cache.clear(), [cache, signature])

  /** Every deliberate stop of a preparation. `settling` is set only for a real run, whose `finally` clears it. */
  function stopPreparing() {
    const wasBusy = guard.busy
    guard.cancel()
    setPreparing(null)
    if (wasBusy) setSettling(true)
  }

  // The app going to the background (switching apps, screen lock) stops a preparation; never a started upload.
  const isPreparing = preparing !== null
  const stopInBackground = useEffectEvent((event: Event) => {
    if (event.type === 'visibilitychange' && document.visibilityState !== 'hidden') return
    stopPreparing()
    setPrepareNote({ text: PREPARE_CANCELLED_TEXT, error: false })
  })
  useEffect(() => {
    if (!isPreparing) return
    const listener = (event: Event) => stopInBackground(event)
    document.addEventListener('visibilitychange', listener)
    window.addEventListener('pagehide', listener)
    return () => {
      document.removeEventListener('visibilitychange', listener)
      window.removeEventListener('pagehide', listener)
    }
  }, [isPreparing])

  useEffect(() => {
    if (!import.meta.env.DEV || !preview) return
    void import('./DevPreviewNav').then((module) => setDevPreviewNav(() => module.DevPreviewNav))
  }, [preview])

  async function openPreview(destination: PreviewScreenName) {
    if (!import.meta.env.DEV || !preview) return
    if (destination === 'upload') {
      setScreen('upload')
      return
    }
    const [fixtures, processing, report] = await Promise.all([
      import('./devPreviewData'),
      import('./ProcessingScreen'),
      import('./ReportScreen'),
    ])
    setDev({ scenarios: fixtures.devScenarios, notice: fixtures.DEV_NOTICE })
    setProcessingScreen(() => processing.default)
    setReportScreen(() => report.default)
    setScreen(destination)
  }

  const scenario = dev?.scenarios.find((candidate) => candidate.id === scenarioId) ?? dev?.scenarios[0]
  const devControls = (active: PreviewScreenName) => import.meta.env.DEV && preview && DevPreviewNav && dev
    ? (
      <DevPreviewNav
        activeScreen={active}
        onSelect={openPreview}
        scenarios={dev.scenarios}
        activeScenarioId={scenario?.id}
        onSelectScenario={setScenarioId}
      />
    )
    : undefined

  if (!preview && live.state.phase === 'review') {
    const { review, fileName } = live.state
    if (showLiveReport && review.report) return <LiveReportScreen review={review} fileName={fileName} onBack={() => setShowLiveReport(false)} />
    return (
      <LiveProcessingScreen
        review={review}
        fileName={fileName}
        onViewReport={review.report ? () => setShowLiveReport(true) : undefined}
        onBack={() => { setShowLiveReport(false); setReviewParam(null); live.reset(); releaseSources() }}
      />
    )
  }
  const working = live.state.phase === 'working' ? live.state : null
  const mode = pages.length > 0 ? 'pages' : 'file'
  const gate = startGate({ mode, hasFile: selectedFile !== null, pages, pending, acknowledged })

  /** A new or edited source: the old error and stop notices no longer apply. */
  function sourceChanged() {
    setUploadStopped(false)
    setPrepareNote(null)
    setTriedStart(false)
    if (live.state.phase === 'error') live.reset() // the old error belongs to the old file; a new file is a fresh attempt
  }

  async function startPages() {
    const run = guard.begin(signature)
    if (run === null) return // a run (possibly cancelled and still stopping) has not ended yet
    setPreparing({ done: 0, total: pages.length })
    let claimed = false
    try {
      const found = cache.get(signature)
      const file = found ?? await resolveUploadFile({ kind: 'pages', pages }, {
        rasterizer,
        signal: run.signal,
        onProgress: (done, total) => { if (!run.signal.aborted) setPreparing({ done, total }) },
      })
      // The single claim point, also on a cache hit: a cancelled or stale run touches no state, cache or network.
      claimed = run.claim()
      if (!claimed) return
      cache.set(signature, file)
      setPreparing(null)
      void live.start(file) // not awaited: live.start reports its own errors, and the guard must not stay busy during the upload
    } catch (error) {
      if (isAbortError(error) || (!claimed && !run.claim())) return
      setPreparing(null)
      setPrepareNote({ text: preparationErrorText(error), error: true }) // nothing was sent; the pages stay
    } finally {
      run.end()
      setSettling(false)
    }
  }

  const progress = preparing
    ? (preparing.done < preparing.total ? `Đang tạo PDF… trang ${preparing.done + 1}/${preparing.total}` : 'Đang ghép các trang thành PDF…')
    : ''
  const liveError = live.state.phase === 'error' ? live.state.message : prepareNote?.error ? prepareNote.text : ''
  const liveStart = preview ? undefined : {
    busy: working !== null || preparing !== null,
    message: progress || (working
      ? (working.step === 'upload' ? 'Đang tải hợp đồng lên bảo mật…' : working.step === 'open' ? 'Đang mở báo cáo…' : 'Đang tạo yêu cầu rà soát. Vui lòng chờ trong giây lát…')
      : liveError || (uploadStopped ? 'Đã dừng tải lên. Tệp vẫn được chọn, bạn có thể bắt đầu lại.' : prepareNote?.text ?? '')),
    isError: !preparing && !working && liveError !== '',
    // Only when the upload may have stored the contract without telling us (lost answer, gateway status), never for a refusal.
    errorNote: mode === 'pages' && live.state.phase === 'error' && live.state.uploadOutcomeUnknown ? UPLOAD_AMBIGUITY_NOTE : undefined,
    onStart: () => {
      if (working || preparing || settling) return
      if (!gate.allowed) { setTriedStart(true); return }
      setTriedStart(false)
      setUploadStopped(false)
      setPrepareNote(null)
      if (mode === 'pages') void startPages()
      else if (selectedFile) void live.start(selectedFile) // the legacy path: the chosen File itself, unchanged
    },
    // Only the network upload is stopped: once a review is requested the backend may already have accepted it (no cancel API).
    onCancel: working?.step === 'upload' ? () => { if (live.cancelUpload()) setUploadStopped(true) } : undefined,
    acknowledged,
    onAcknowledgedChange: setAcknowledged,
    blockReason: triedStart && !gate.allowed ? gate.reason : undefined,
    settling,
    onCancelPrepare: preparing ? () => { stopPreparing(); setPrepareNote({ text: PREPARE_CANCELLED_TEXT, error: false }) } : undefined,
  }

  // Sources are exclusive: adding pages replaces a chosen file (after asking), and every page edit is a fresh attempt.
  const multi: MultiPageControls | undefined = preview ? undefined : {
    ...controls,
    onAddFiles: (files) => {
      if (files.length === 0) return
      if (selectedFile) {
        if (!window.confirm('Thay thế tệp đã chọn?')) return
        setSelectedFile(null)
        setAcknowledged(false)
      }
      sourceChanged()
      controls.onAddFiles(files)
    },
    onRemove: (id) => { sourceChanged(); controls.onRemove(id) },
    onMove: (id, direction) => { sourceChanged(); controls.onMove(id, direction) },
    onClear: () => { sourceChanged(); controls.onClear() },
  }

  if (import.meta.env.DEV && preview && screen === 'processing' && dev && scenario && ProcessingScreen) {
    return (
      <ProcessingScreen
        review={scenario.review}
        fileName={scenario.fileName}
        devNotice={dev.notice}
        devControls={devControls('processing')}
        onViewReport={() => setScreen('report')}
        onBack={() => setScreen('upload')}
      />
    )
  }
  if (import.meta.env.DEV && preview && screen === 'report' && dev && scenario && ReportScreen) {
    return (
      <ReportScreen
        review={scenario.review}
        fileName={scenario.fileName}
        devNotice={dev.notice}
        devControls={devControls('report')}
        onBack={() => setScreen('processing')}
        onSavePreview={onSavePreviewReport && scenario.review.report ? () => onSavePreviewReport(scenario.review) : undefined}
      />
    )
  }

  return (
    <ContractReview
      onBack={() => {
        if (pages.length > 0 && !window.confirm('Bỏ các trang đã chọn?')) return
        stopPreparing()
        onBack()
      }}
      selectedFile={selectedFile}
      onSelectedFileChange={(file) => {
        // An invalid pick reports null while nothing was selected (null -> null): the source did not change, so a pending
        // retry (its contract and Idempotency-Key) must survive; resetting here would cost a second review.
        if (file === selectedFile) return
        if (file && pages.length > 0) {
          if (!window.confirm('Thay thế các trang đã chọn?')) return
          controls.onClear()
        }
        setSelectedFile(file)
        if (file !== selectedFile) setAcknowledged(false)
        sourceChanged()
      }}
      validationMessage={validationMessage}
      onValidationMessageChange={setValidationMessage}
      liveStart={liveStart}
      multi={multi}
      devPreviewControls={import.meta.env.DEV && preview && DevPreviewNav
        ? <DevPreviewNav activeScreen="upload" onSelect={openPreview} />
        : undefined}
    />
  )
}
