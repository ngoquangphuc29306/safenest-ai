import './ui.css'

export type StatusKind = 'loading' | 'empty' | 'error'

/** One list state, announced to screen readers: loading and empty as a polite status, an error as an alert with its retry. */
export default function StatusState({ kind, message, onRetry, retryLabel = 'Thử lại' }: {
  kind: StatusKind
  message: string
  onRetry?: () => void
  retryLabel?: string
}) {
  return (
    <div className={`sn-status sn-status--${kind}`} role={kind === 'error' ? 'alert' : 'status'}>
      {kind === 'loading' && <span className="sn-status__spinner" aria-hidden="true" />}
      <p className="sn-status__message">{message}</p>
      {kind === 'error' && onRetry && <button className="sn-status__retry" type="button" onClick={onRetry}>{retryLabel}</button>}
    </div>
  )
}
