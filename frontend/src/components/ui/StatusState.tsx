import './ui.css'

export type StatusKind = 'loading' | 'empty' | 'error'

/**
 * One list state, announced to screen readers: loading and empty as a polite status, an error as an alert.
 * `title` names the state, `message` says what to do; an error offers `onRetry`, any state may offer one extra `action`.
 */
export default function StatusState({ kind, title, message, onRetry, retryLabel = 'Thử lại', action }: {
  kind: StatusKind
  title?: string
  message: string
  onRetry?: () => void
  retryLabel?: string
  action?: { label: string; onClick: () => void }
}) {
  return (
    <div className={`sn-status sn-status--${kind}`} role={kind === 'error' ? 'alert' : 'status'}>
      {kind === 'loading'
        ? <span className="sn-status__spinner" aria-hidden="true" />
        : <StatusIcon kind={kind} />}
      {title && <h2 className="sn-status__title">{title}</h2>}
      <p className="sn-status__message">{message}</p>
      {kind === 'error' && onRetry && <button className="sn-status__retry" type="button" onClick={onRetry}>{retryLabel}</button>}
      {action && <button className="sn-status__action" type="button" onClick={action.onClick}>{action.label}</button>}
    </div>
  )
}

function StatusIcon({ kind }: { kind: 'empty' | 'error' }) {
  return (
    <span className="sn-status__icon" aria-hidden="true">
      <svg viewBox="0 0 24 24">
        {kind === 'empty'
          ? <><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5M8.5 11h5" /></>
          : <><path d="M12 3.5 21 19.5H3z" /><path d="M12 10v4.5M12 17h.01" /></>}
      </svg>
    </span>
  )
}
