import { useEffect, useState, type ComponentType } from 'react'
import ContractReview from './ContractReview'
import type { DevPreviewNavProps, PreviewScreenName } from './DevPreviewNav'
import type { DevReviewScenario } from './devPreviewData'
import type { ReviewResponse } from './types'
import './workflow-screens.css'

type ProcessingScreenComponent = (typeof import('./ProcessingScreen'))['default']
type ReportScreenComponent = (typeof import('./ReportScreen'))['default']
type DevData = { scenarios: DevReviewScenario[]; notice: string }

/**
 * The upload screen plus, in the development preview only, the status and report screens fed by synthetic backend DTOs.
 * Nothing here fetches or polls: P0-4/P1 will pass real review data into the same screens.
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
      onSelectedFileChange={setSelectedFile}
      validationMessage={validationMessage}
      onValidationMessageChange={setValidationMessage}
      devPreviewControls={import.meta.env.DEV && preview && DevPreviewNav
        ? <DevPreviewNav activeScreen="upload" onSelect={openPreview} />
        : undefined}
    />
  )
}
