import { useEffect, useId, useRef, useState } from 'react'
import type { ChangeEvent } from 'react'
import { Camera, ChevronDown, ChevronUp, Eye, Images, Trash2 } from 'lucide-react'
import { CAPACITY_FULL_TEXT, LOW_RESOLUTION_TEXT, PAGE_PROBLEM_TEXT, moveAnnouncement, notAddedText, removeAnnouncement } from './pageMessages.ts'
import type { MultiPageControls } from './types.ts'
import './pages.css'

interface PageListProps {
  controls: MultiPageControls
  disabled: boolean
}

type Control = 'up' | 'down' | 'remove' | 'view'
type FocusTarget = { id: string; control: Control } | 'add'

// Opens the original file; the URL lives only while the new tab loads it (same as ContractReview's previewFile).
function openOriginal(file: File) {
  const url = URL.createObjectURL(file)
  window.open(url, '_blank', 'noopener,noreferrer')
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

export function PageList({ controls, disabled }: PageListProps) {
  const { pages, notAdded, thumbnails, atCapacity } = controls
  const [announcement, setAnnouncement] = useState('')
  const buttons = useRef(new Map<string, HTMLButtonElement>())
  const addInput = useRef<HTMLInputElement>(null)
  const focusAfterRender = useRef<FocusTarget | null>(null)
  const addDisabled = atCapacity || disabled
  const capacityId = useId()

  // Rows are re-ordered or removed under the focused button; put focus back on a known control, not the page.
  useEffect(() => {
    const target = focusAfterRender.current
    if (!target) return
    focusAfterRender.current = null
    if (target === 'add') {
      addInput.current?.focus()
      return
    }
    const button = buttons.current.get(`${target.id}:${target.control}`)
    const fallback = buttons.current.get(`${target.id}:${target.control === 'up' ? 'down' : 'up'}`)
    ;(button && !button.disabled ? button : fallback)?.focus()
  }, [pages])

  function buttonRef(id: string, control: Control) {
    const key = `${id}:${control}`
    return (element: HTMLButtonElement | null) => {
      if (element) buttons.current.set(key, element)
      else buttons.current.delete(key)
    }
  }

  function move(index: number, direction: 'up' | 'down') {
    const id = pages[index].id
    focusAfterRender.current = { id, control: direction }
    controls.onMove(id, direction)
    setAnnouncement(moveAnnouncement(index + (direction === 'up' ? 0 : 2), pages.length))
  }

  function remove(index: number) {
    const neighbour = pages[index + 1] ?? pages[index - 1]
    // Not the neighbour's "Xóa": a keyboard or switch user pressing Enter twice would delete two pages.
    focusAfterRender.current = neighbour ? { id: neighbour.id, control: 'view' } : 'add'
    controls.onRemove(pages[index].id)
    setAnnouncement(removeAnnouncement(index + 1))
  }

  function addFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.currentTarget.files ?? [])
    // Reset so choosing the same photo again still fires change.
    event.currentTarget.value = ''
    if (files.length > 0) controls.onAddFiles(files)
  }

  return (
    // Keyboard focus only (:focus-visible): WebKit does not apply the scroller's scroll-padding when focus lands on a control
    // already inside the scrollport (e.g. under the sticky bottom bar), scrollIntoView does. Pointer focus must never scroll:
    // the list would move between press and release and the click/tap would be lost.
    <section className="page-list" aria-label="Các trang hợp đồng"
      onFocus={(event) => { if (event.target.matches(':focus-visible')) event.target.scrollIntoView?.({ block: 'nearest' }) }}>
      {pages.length > 0 && (
        <ol className="page-list__rows">
          {pages.map((page, index) => {
            const number = index + 1
            const thumbnail = thumbnails.get(page.id)
            return (
              <li key={page.id} className="page-list__row">
                {thumbnail && !page.problem
                  ? <img className="page-list__thumb" src={thumbnail} alt="" />
                  : <span className="page-list__thumb page-list__thumb--placeholder" aria-hidden="true" />}
                <div className="page-list__details">
                  <span className="page-list__label">Trang {number}</span>
                  {page.problem && <p className="page-list__problem">{`${PAGE_PROBLEM_TEXT[page.problem]} (${page.file.name})`}</p>}
                  {page.warnings.some((warning) => warning.kind === 'low-resolution') && (
                    <p className="page-list__warning">{LOW_RESOLUTION_TEXT}</p>
                  )}
                  <button ref={buttonRef(page.id, 'view')} className="page-list__view" type="button" onClick={() => openOriginal(page.file)} aria-label={`Xem lớn trang ${number}`}>
                    <Eye aria-hidden="true" /> Xem lớn
                  </button>
                </div>
                <div className="page-list__actions">
                  <button ref={buttonRef(page.id, 'up')} className="page-list__icon-button" type="button"
                    onClick={() => move(index, 'up')} disabled={disabled || index === 0} aria-label={`Chuyển trang ${number} lên trước`}>
                    <ChevronUp aria-hidden="true" />
                  </button>
                  <button ref={buttonRef(page.id, 'down')} className="page-list__icon-button" type="button"
                    onClick={() => move(index, 'down')} disabled={disabled || index === pages.length - 1} aria-label={`Chuyển trang ${number} xuống sau`}>
                    <ChevronDown aria-hidden="true" />
                  </button>
                  <button ref={buttonRef(page.id, 'remove')} className="page-list__icon-button" type="button"
                    onClick={() => remove(index)} disabled={disabled} aria-label={`Xóa trang ${number}`}>
                    <Trash2 aria-hidden="true" />
                  </button>
                </div>
              </li>
            )
          })}
        </ol>
      )}

      <p className="sn-visually-hidden" role="status">{announcement}</p>

      {notAdded.length > 0 && (
        <div className="page-list__not-added" role="alert">
          <p>{notAddedText(notAdded.map((file) => file.name))}</p>
          <button className="page-list__dismiss" type="button" onClick={controls.onDismissNotAdded}>Đã hiểu</button>
        </div>
      )}

      <div className="page-list__add">
        <label className="page-list__pick" aria-disabled={addDisabled || undefined}>
          <input ref={addInput} type="file" accept="image/jpeg,image/png" multiple onChange={addFiles} disabled={addDisabled}
            aria-describedby={atCapacity ? capacityId : undefined} />
          <Images aria-hidden="true" /> Chọn nhiều ảnh
        </label>
        <label className="page-list__capture" aria-disabled={addDisabled || undefined}>
          <input type="file" accept="image/jpeg,image/png" capture="environment" onChange={addFiles} disabled={addDisabled}
            aria-describedby={atCapacity ? capacityId : undefined} />
          <Camera aria-hidden="true" /> Chụp từng trang
        </label>
        {atCapacity && <p id={capacityId} className="page-list__capacity">{CAPACITY_FULL_TEXT}</p>}
      </div>
    </section>
  )
}
