import { useEffect, useState, type ComponentType } from 'react'
import ContractReview from './ContractReview'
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
        onBack={() => { setShowLiveReport(false); setReviewParam(null); live.reset() }}
      />
    )
  }
  const working = live.state.phase === 'working' ? live.state : null
  const liveStart = preview ? undefined : {
    busy: working !== null,
    message: working
      ? (working.step === 'upload' ? 'Đang tải hợp đồng lên bảo mật…' : working.step === 'open' ? 'Đang mở báo cáo…' : 'Đang tạo yêu cầu rà soát. Vui lòng chờ trong giây lát…')
      : live.state.phase === 'error' ? live.state.message : uploadStopped ? 'Đã dừng tải lên. Tệp vẫn được chọn, bạn có thể bắt đầu lại.' : '',
    isError: live.state.phase === 'error',
    onStart: () => { if (selectedFile && !working) { setUploadStopped(false); void live.start(selectedFile) } },
    // Only the network upload is stopped: once a review is requested the backend may already have accepted it (no cancel API).
    onCancel: working?.step === 'upload' ? () => { if (live.cancelUpload()) setUploadStopped(true) } : undefined,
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
      onBack={onBack}
      selectedFile={selectedFile}
      onSelectedFileChange={(file) => {
        setSelectedFile(file)
        setUploadStopped(false)
        if (live.state.phase === 'error') live.reset() // the old error belongs to the old file; a new file is a fresh attempt
      }}
      validationMessage={validationMessage}
      onValidationMessageChange={setValidationMessage}
      liveStart={liveStart}
      devPreviewControls={import.meta.env.DEV && preview && DevPreviewNav
        ? <DevPreviewNav activeScreen="upload" onSelect={openPreview} />
        : undefined}
    />
  )
}
