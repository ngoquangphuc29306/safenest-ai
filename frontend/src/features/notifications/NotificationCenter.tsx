import { useMemo, useState } from 'react'
import type { AccountRole } from '../account/types'
import type { NotificationFilter, NotificationItem } from './types'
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

  return (
    <main className="safe-room notification-center" aria-label="Trung tâm thông báo">
      <header className="notification-center__header">
        <button className="notification-center__back" type="button" aria-label="Quay lại" onClick={onBack}><BackIcon /></button>
        <div className="notification-center__heading"><h1>Thông báo</h1><span>{role === 'tenant' ? 'Người thuê trọ' : 'Chủ cho thuê'}</span></div>
        <span className="notification-center__unread" aria-label={`${unreadCount} thông báo chưa đọc`}>{unreadCount}</span>
      </header>

      {preview && <p className="notification-center__preview" role="note">Bản xem trước phát triển · Dữ liệu minh họa, không phải thông báo thật.</p>}

      <div className="notification-center__toolbar">
        <div className="notification-center__filters" role="group" aria-label="Lọc thông báo">
          {filters.map((item) => <button key={item.id} type="button" aria-pressed={filter === item.id} className={filter === item.id ? 'is-active' : ''} onClick={() => setFilter(item.id)}>{item.label}<span>{counts[item.id]}</span></button>)}
        </div>
        <button className="notification-center__mark-all" type="button" disabled={unreadCount === 0} onClick={onMarkAllRead}>Đánh dấu tất cả đã đọc</button>
      </div>

      <section className="notification-center__list" aria-live="polite">
        {visibleNotifications.length ? visibleNotifications.map((item) => {
          const isRead = readIds.has(item.id)
          return (
            <article className={`notification-card${isRead ? ' is-read' : ' is-unread'}`} key={item.id}>
              <span className={`notification-card__icon notification-card__icon--${iconTone(item.type)}`} aria-hidden="true"><NoticeIcon /></span>
              <div className="notification-card__content">
                <div className="notification-card__title-row"><h2>{item.title}</h2>{!isRead && <span className="notification-card__unread-dot" aria-label="Chưa đọc" />}</div>
                <p>{item.description}</p>
                <time dateTime={item.createdAt}>{formatDate(item.createdAt)}</time>
                {item.destination && <button className="notification-card__open" type="button" onClick={() => onOpenDestination(item)}>Mở nội dung <span aria-hidden="true">›</span></button>}
              </div>
              {!isRead && <button className="notification-card__mark-read" type="button" aria-label={`Đánh dấu đã đọc: ${item.title}`} onClick={() => onMarkRead(item.id)}><CheckIcon /></button>}
            </article>
          )
        }) : <div className="notification-center__empty"><span><NoticeIcon /></span><h2>{emptyTitle(filter)}</h2><p>{emptyDescription(filter)}</p></div>}
      </section>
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

function BackIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6M9 12h12" /></svg> }
function NoticeIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4" /></svg> }
function CheckIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6" /></svg> }
