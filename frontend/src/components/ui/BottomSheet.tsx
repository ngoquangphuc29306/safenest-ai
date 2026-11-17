import { useEffect, useId, useRef, type ReactNode, type RefObject } from 'react'
import './ui.css'

/**
 * A modal sheet on the native <dialog>: the browser keeps focus inside, makes the page behind inert, closes on Escape and
 * returns focus to the control that opened it (only if that control had focus: Safari does not focus a button on click/tap, so
 * `returnFocusTo` names the opener explicitly); the page behind is inert.
 * `footer` stays pinned to the bottom of the sheet. The keyboard lifts it only where the browser resizes the layout for the
 * keyboard (index.html: interactive-widget=resizes-content — Chrome/Firefox on Android); on iOS Safari the keyboard can still
 * cover it until "Done" is pressed. The safe-area padding only takes effect if the page opts into viewport-fit=cover.
 */
export default function BottomSheet({ open, onClose, title, children, footer, returnFocusTo }: {
  open: boolean
  onClose: () => void
  /** The control that opened the sheet; it receives focus when the sheet closes. */
  returnFocusTo?: RefObject<HTMLElement | null>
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
      onClose={() => { returnFocusTo?.current?.focus(); onClose() }}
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
