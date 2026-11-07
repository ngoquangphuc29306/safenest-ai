export type PreviewScreenName = 'upload' | 'processing' | 'report'

export interface DevPreviewNavProps {
  activeScreen: PreviewScreenName
  onSelect: (screen: PreviewScreenName) => void
}

const screens: Array<{ id: PreviewScreenName; label: string }> = [
  { id: 'upload', label: 'Tải lên' },
  { id: 'processing', label: 'Đang xử lý' },
  { id: 'report', label: 'Báo cáo' },
]

export function DevPreviewNav({ activeScreen, onSelect }: DevPreviewNavProps) {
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
    </nav>
  )
}
