export type ListingModerationStatus = 'pending_review' | 'approved' | 'rejected'
export type ListingPublicationState = 'published' | 'not_published'
export type LandlordVerificationStatus = 'unverified' | 'pending' | 'verified'

export interface LandlordListingPreview {
  id: string
  title: string
  district: string
  province: string
  areaM2: number | null
  rentVnd: number
  moderationStatus: ListingModerationStatus
  publicationState: ListingPublicationState
  imageUrl: string | null
}

export interface LandlordNoticePreview {
  id: string
  title: string
  message: string
  status: 'pending_review' | 'approved' | 'rejected'
}

export interface LandlordDashboardPreviewData {
  listings: LandlordListingPreview[]
  notices: LandlordNoticePreview[]
  verificationStatus: LandlordVerificationStatus
}

export type LandlordNavigationDestination = 'home' | 'create-listing' | 'rooms' | 'account'
