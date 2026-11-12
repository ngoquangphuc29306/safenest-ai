import { useMemo, useRef, useState } from 'react'
import { ArrowLeft, Bell, Check, CheckCheck, ChevronRight } from 'lucide-react'
import type { AccountRole } from '../account/types'
import type { NotificationFilter, NotificationItem } from './types'
import '../../components/ui/ui.css'
import './notification-center.css'

interface NotificationCenterProps {
  role: AccountRole
  notifications: NotificationItem[]
  readIds: ReadonlySet<string>
  preview: boolean
  onBack: () => void
  onMarkRead: (id: string) => void
  onMarkAllRead: () => void
  onOpenDestination: (item: NotificationItem) => void
}

const filters: { id: NotificationFilter; label: string }[] = [
  { id: 'all', label: 'Tất cả' },
  { id: 'unread', label: 'Chưa đọc' },
  { id: 'read', label: 'Đã đọc' },
]

export default function NotificationCenter({ role, notifications, readIds, preview, onBack, onMarkRead, onMarkAllRead, onOpenDestination }: NotificationCenterProps) {
  const [filter, setFilter] = useState<NotificationFilter>('all')
  const list = useRef<HTMLDivElement>(null)
  const unreadCount = notifications.reduce((count, item) => count + (readIds.has(item.id) ? 0 : 1), 0)
  const counts: Record<NotificationFilter, number> = {
    all: notifications.length,
    unread: unreadCount,
    read: notifications.length - unreadCount,
  }
  const visibleNotifications = useMemo(() => notifications.filter((item) => {
    const isRead = readIds.has(item.id)
    return filter === 'all' || (filter === 'read' ? isRead : !isRead)
  }), [filter, notifications, readIds])

  // "Đánh dấu tất cả đã đọc" disables itself once everything is read, which would drop focus to the page: keep it on the list.
  function markAllRead() {
    onMarkAllRead()
    window.setTimeout(() => list.current?.focus(), 0)
  }

  // The "đánh dấu đã đọc" button disappears once used: keep focus on its item (or the list if the item left the filter).
  function markRead(id: string) {
    onMarkRead(id)
    window.setTimeout(() => (document.getElementById(`notification-${id}`) ?? list.current)?.focus(), 0)
  }

  return (
    <main className="safe-room notification-center" aria-label="Trung tâm thông báo">
      <header className="notification-center__header">
        <button className="notification-center__back" type="button" aria-label="Quay lại" onClick={onBack}><ArrowLeft aria-hidden="true" /></button>
        <div className="notification-center__heading"><h1>Thông báo</h1><span>{role === 'tenant' ? 'Người thuê trọ' : 'Chủ cho thuê'}</span></div>
        <p className="notification-center__unread"><span aria-hidden="true">{unreadCount}</span><span className="sn-visually-hidden">{unreadCount} thông báo chưa đọc</span></p>
      </header>

      {preview && <p className="notification-center__preview" role="note">Bản xem trước phát triển · Dữ liệu minh họa, không phải thông báo thật.</p>}

      <div className="notification-center__toolbar">
        <div className="notification-center__filters" role="group" aria-label="Lọc thông báo">
          {filters.map((item) => (
            <button key={item.id} type="button" aria-pressed={filter === item.id} className={filter === item.id ? 'is-active' : ''} onClick={() => setFilter(item.id)}>
              {item.label} <span>{counts[item.id]}</span>
            </button>
          ))}
        </div>
        <button className="notification-center__mark-all" type="button" disabled={unreadCount === 0} onClick={markAllRead}><CheckCheck aria-hidden="true" /> Đánh dấu tất cả đã đọc</button>
      </div>

      <div className="notification-center__list" ref={list} tabIndex={-1} role="region" aria-label="Danh sách thông báo">
        {/* The one live region of the list (always mounted): it carries the count, or the empty-state title, so each change is
            announced once. The empty-state box below is plain content, not a second live region. */}
        <p className="sn-visually-hidden" role="status">{visibleNotifications.length ? `${visibleNotifications.length} thông báo` : emptyTitle(filter)}</p>
        {visibleNotifications.length ? (
          <ul>
            {visibleNotifications.map((item) => {
              const isRead = readIds.has(item.id)
              return (
                <li key={item.id}>
                  <article className={`notification-card${isRead ? ' is-read' : ' is-unread'}`} id={`notification-${item.id}`} tabIndex={-1} aria-labelledby={`notification-${item.id}-title`}>
                    <span className={`notification-card__icon notification-card__icon--${iconTone(item.type)}`} aria-hidden="true"><Bell /></span>
                    <div className="notification-card__content">
                      <h2 id={`notification-${item.id}-title`}>{item.title}</h2>
                      {!isRead && <p className="notification-card__state"><span aria-hidden="true" className="notification-card__unread-dot" />Chưa đọc</p>}
                      <p>{item.description}</p>
                      <time dateTime={item.createdAt}>{formatDate(item.createdAt)}</time>
                      <div className="notification-card__actions">
                        {item.destination && <button className="notification-card__open" type="button" onClick={() => onOpenDestination(item)}>Mở nội dung <ChevronRight aria-hidden="true" /></button>}
                        {!isRead && <button className="notification-card__mark-read" type="button" aria-label={`Đánh dấu đã đọc: ${item.title}`} onClick={() => markRead(item.id)}><Check aria-hidden="true" /> Đã đọc</button>}
                      </div>
                    </div>
                  </article>
                </li>
              )
            })}
          </ul>
        ) : (
          <div className="notification-center__empty">
            <span aria-hidden="true"><Bell /></span>
            <h2>{emptyTitle(filter)}</h2>
            <p>{emptyDescription(filter)}</p>
          </div>
        )}
      </div>
    </main>
  )
}

function emptyTitle(filter: NotificationFilter) {
  if (filter === 'unread') return 'Bạn đã đọc hết thông báo'
  if (filter === 'read') return 'Chưa có thông báo đã đọc'
  return 'Chưa có thông báo'
}

function emptyDescription(filter: NotificationFilter) {
  if (filter === 'unread') return 'Thông báo mới sẽ xuất hiện tại đây.'
  if (filter === 'read') return 'Các thông báo đã đọc sẽ hiển thị tại đây.'
  return 'Khi có cập nhật, thông báo sẽ hiển thị tại đây.'
}

function formatDate(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }).format(date)
}

function iconTone(type: string) {
  if (type.includes('contract') || type === 'ai_review') return 'contract'
  if (type.includes('listing')) return 'listing'
  if (type.includes('account') || type.includes('verification')) return 'account'
  return 'system'
}
