import type { NotificationsByRole } from './types'

/** Illustrative-only records. These are not administrator decisions or real events. */
export function createDevNotificationsByRole(): NotificationsByRole {
  return {
    tenant: [
      {
        id: 'tenant-preview-room-favorite',
        type: 'room_favorite',
        title: 'Hoạt động phòng trọ (mẫu)',
        description: 'Đây là thông báo minh họa về phòng trọ bạn đã lưu.',
        createdAt: '2026-11-07T08:30:00+07:00',
        destination: { role: 'tenant', screen: 'safe-room' },
      },
      {
        id: 'tenant-preview-contract',
        type: 'rental_contract',
        title: 'Cập nhật hợp đồng (mẫu)',
        description: 'Nội dung minh họa cho thông báo liên quan đến hợp đồng thuê.',
        createdAt: '2026-11-06T15:10:00+07:00',
        destination: { role: 'tenant', screen: 'contracts' },
      },
      {
        id: 'tenant-preview-ai-review',
        type: 'ai_review',
        title: 'Rà soát hợp đồng (mẫu)',
        description: 'Thông báo minh họa về luồng rà soát hợp đồng.',
        createdAt: '2026-11-05T10:00:00+07:00',
        destination: { role: 'tenant', screen: 'ai-review' },
      },
      {
        id: 'tenant-preview-system',
        type: 'system',
        title: 'Thông tin ứng dụng (mẫu)',
        description: 'Đây là nội dung hệ thống minh họa trong bản xem trước.',
        createdAt: '2026-11-04T09:00:00+07:00',
      },
    ],
    landlord: [
      {
        id: 'landlord-preview-listing-pending',
        type: 'listing_pending_review',
        title: 'Tin đăng đang chờ duyệt (mẫu)',
        description: 'Đây là trạng thái minh họa, không phải kết quả duyệt thật.',
        createdAt: '2026-11-07T08:30:00+07:00',
        destination: { role: 'landlord', screen: 'rooms' },
      },
      {
        id: 'landlord-preview-listing-result',
        type: 'listing_moderation',
        title: 'Cập nhật tin đăng (mẫu)',
        description: 'Nội dung minh họa cho cập nhật kiểm duyệt tin đăng.',
        createdAt: '2026-11-06T14:00:00+07:00',
        destination: { role: 'landlord', screen: 'rooms' },
      },
      {
        id: 'landlord-preview-verification',
        type: 'account_verification',
        title: 'Cập nhật xác minh tài khoản (mẫu)',
        description: 'Thông tin minh họa; chưa kết nối dịch vụ xác minh thật.',
        createdAt: '2026-11-05T11:25:00+07:00',
        destination: { role: 'landlord', screen: 'account' },
      },
      {
        id: 'landlord-preview-system',
        type: 'system',
        title: 'Thông tin ứng dụng (mẫu)',
        description: 'Đây là nội dung hệ thống minh họa trong bản xem trước.',
        createdAt: '2026-11-04T09:00:00+07:00',
      },
    ],
  }
}
