export type PreviewScreenName = 'upload' | 'processing' | 'report'

export interface DevPreviewScenarioOption {
  id: string
  label: string
}

export interface DevPreviewNavProps {
  activeScreen: PreviewScreenName
  onSelect: (screen: PreviewScreenName) => void
  /** Scenario picker for the data-driven screens (processing/report). */
  scenarios?: DevPreviewScenarioOption[]
  activeScenarioId?: string
  onSelectScenario?: (scenarioId: string) => void
}

const screens: Array<{ id: PreviewScreenName; label: string }> = [
  { id: 'upload', label: 'Tải lên' },
  { id: 'processing', label: 'Trạng thái' },
  { id: 'report', label: 'Báo cáo' },
]

export function DevPreviewNav({ activeScreen, onSelect, scenarios, activeScenarioId, onSelectScenario }: DevPreviewNavProps) {
  return (
    <nav className="review-dev-nav" aria-label="Điều hướng xem trước phát triển">
      <p className="review-dev-nav__label">DEV PREVIEW · DỮ LIỆU MINH HỌA</p>
      <div className="review-dev-nav__screens">
        {screens.map((screen) => (
          <button
            key={screen.id}
            className="review-dev-nav__button"
            type="button"
            aria-current={activeScreen === screen.id ? 'page' : undefined}
            onClick={() => onSelect(screen.id)}
          >
            {screen.label}
          </button>
        ))}
      </div>
      {scenarios && onSelectScenario && activeScreen !== 'upload' && (
        <label className="review-dev-nav__scenario">
          Kịch bản
          <select value={activeScenarioId} onChange={(event) => onSelectScenario(event.target.value)}>
            {scenarios.map((scenario) => <option key={scenario.id} value={scenario.id}>{scenario.label}</option>)}
          </select>
        </label>
      )}
    </nav>
  )
}
