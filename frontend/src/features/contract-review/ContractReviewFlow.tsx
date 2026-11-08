import { useEffect, useState, type ComponentType } from 'react'
import ContractReview from './ContractReview'
import type { DevPreviewNavProps, PreviewScreenName } from './DevPreviewNav'
import type { DevReviewPreview } from './types'
import './workflow-screens.css'

type ProcessingScreenComponent = (typeof import('./ProcessingScreen'))['default']
type ReportScreenComponent = (typeof import('./ReportScreen'))['default']

export default function ContractReviewFlow({ onBack, onSavePreviewReport }: {
  onBack: () => void
  onSavePreviewReport?: (report: DevReviewPreview['report']) => void
}) {
  const [screen, setScreen] = useState<PreviewScreenName>('upload')
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [validationMessage, setValidationMessage] = useState('')
  const [preview, setPreview] = useState<DevReviewPreview | null>(null)
  const [DevPreviewNav, setDevPreviewNav] = useState<ComponentType<DevPreviewNavProps> | null>(null)
  const [ProcessingScreen, setProcessingScreen] = useState<ProcessingScreenComponent | null>(null)
  const [ReportScreen, setReportScreen] = useState<ReportScreenComponent | null>(null)

  useEffect(() => {
    if (!import.meta.env.DEV) return
    void import('./DevPreviewNav').then((module) => setDevPreviewNav(() => module.DevPreviewNav))
  }, [])

  async function openPreview(destination: PreviewScreenName) {
    if (!import.meta.env.DEV) return
    if (destination === 'upload') {
      setScreen('upload')
      return
    }
    if (destination === 'processing') {
      const [fixture, module] = await Promise.all([
        import('./devPreviewData'),
        import('./ProcessingScreen'),
      ])
      setPreview(fixture.default)
      setProcessingScreen(() => module.default)
    } else {
      const [fixture, module] = await Promise.all([
        import('./devPreviewData'),
        import('./ReportScreen'),
      ])
      setPreview(fixture.default)
      setReportScreen(() => module.default)
    }
    setScreen(destination)
  }

  if (screen === 'processing' && preview && ProcessingScreen) {
    return <ProcessingScreen preview={preview.processing} onBack={() => setScreen('upload')} onOpenPreview={openPreview} />
  }
  if (screen === 'report' && preview && ReportScreen) {
    return (
      <ReportScreen
        preview={preview.report}
        onBack={() => setScreen('processing')}
        onOpenPreview={openPreview}
        onSavePreview={import.meta.env.DEV && onSavePreviewReport ? () => onSavePreviewReport(preview.report) : undefined}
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
      devPreviewControls={import.meta.env.DEV && DevPreviewNav
        ? <DevPreviewNav activeScreen="upload" onSelect={openPreview} />
        : undefined}
    />
  )
}
