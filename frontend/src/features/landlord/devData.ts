import type { LandlordDashboardPreviewData } from './types'

/** Illustrative dashboard records. Import this module only from development code. */
export function createDevLandlordDashboardData(): LandlordDashboardPreviewData {
  return {
    verificationStatus: 'unverified',
    listings: [
      {
        id: 'preview-listing-approved',
        title: 'Phòng gần trường đại học',
        district: 'Liên Chiểu',
        province: 'Đà Nẵng',
        areaM2: 21,
        rentVnd: 2_000_000,
        moderationStatus: 'approved',
        publicationState: 'published',
        imageUrl: null,
      },
      {
        id: 'preview-listing-pending',
        title: 'Phòng khép kín',
        district: 'Hòa Khánh',
        province: 'Đà Nẵng',
        areaM2: 25,
        rentVnd: 2_500_000,
        moderationStatus: 'pending_review',
        publicationState: 'not_published',
        imageUrl: null,
      },
      {
        id: 'preview-listing-rejected',
        title: 'Phòng trọ có gác',
        district: 'Thanh Khê',
        province: 'Đà Nẵng',
        areaM2: 18,
        rentVnd: 2_200_000,
        moderationStatus: 'rejected',
        publicationState: 'not_published',
        imageUrl: null,
      },
      {
        id: 'preview-listing-approved-unpublished',
        title: 'Phòng có cửa sổ',
        district: 'Hải Châu',
        province: 'Đà Nẵng',
        areaM2: 20,
        rentVnd: 2_400_000,
        moderationStatus: 'approved',
        publicationState: 'not_published',
        imageUrl: null,
      },
    ],
    notices: [
      {
        id: 'preview-moderation-notice',
        title: 'Tin đăng đang chờ kiểm duyệt',
        message: 'Đây là thông báo minh họa trong bản xem trước phát triển.',
        status: 'pending_review',
      },
    ],
  }
}
