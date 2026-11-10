import type { AccountRole } from '../account/types'

export type NotificationFilter = 'all' | 'unread' | 'read'

export type NotificationDestination =
  | { role: 'tenant'; screen: 'safe-room' | 'contracts' | 'account' | 'ai-review' }
  | { role: 'landlord'; screen: 'home' | 'rooms' | 'create-listing' | 'account' }

/** Frontend notification view model. It is not a backend response contract. */
export interface NotificationItem {
  id: string
  type: string
  title: string
  description: string
  createdAt: string
  destination?: NotificationDestination
}

export type NotificationsByRole = Record<AccountRole, NotificationItem[]>
