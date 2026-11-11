import { useEffect, useId, useRef, type ReactNode } from 'react'
import './ui.css'

/**
 * A modal sheet on the native <dialog>: the browser keeps focus inside, makes the page behind inert, closes on Escape and
 * returns focus to the control that opened it. The page behind does not scroll while it is open (ui.css).
 * `footer` stays pinned to the bottom of the sheet (above the safe area and the on-screen keyboard), so its actions stay reachable.
 */
export default function BottomSheet({ open, onClose, title, children, footer }: {
  open: boolean
  onClose: () => void
  title: string
  children: ReactNode
  footer?: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])

  return (
    <dialog
      ref={ref}
      className="sn-sheet"
      aria-labelledby={titleId}
      onClose={onClose}
      onClick={(event) => { if (event.target === event.currentTarget) onClose() }}
    >
      <div className="sn-sheet__panel">
        <header className="sn-sheet__header">
          <h2 id={titleId}>{title}</h2>
          <button className="sn-sheet__close" type="button" aria-label="Đóng" onClick={onClose}>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
          </button>
        </header>
        <div className="sn-sheet__body">{children}</div>
        {footer && <div className="sn-sheet__footer">{footer}</div>}
      </div>
    </dialog>
  )
}
