import { useEffect, useState } from 'react'
import '../App.css'
import Onboarding from './Onboarding'
import Login from './Login'
import Register from './Register'
import RoleSelection, { type Role } from './RoleSelection'
import ForgotPassword from './ForgotPassword'
import ConfirmEmail from './ConfirmEmail'
import ResetPassword from './ResetPassword'
import AccountError from './AccountError'
import SessionLoading from './SessionLoading'
import PreviewHomePage from './PreviewHomePage'
import SearchPage from './SearchPage'
import SearchResultsPage from './SearchResultsPage'
import RoomDetailPage from './RoomDetailPage'
import { activeRoleOf, isRoomPath, landingFor, pathByScreen, resolveScreen, screenForPath, type GuardAccount, type Screen, type ShellRole } from './navigation'
import { clearPreviewRole, frontendPreviewEnabled, getPreviewRole, savePreviewRole } from './frontendPreview'
import { useAuth } from '../lib/auth/useAuth'
import SafeRoom, { type SafeRoomNavigationDestination } from '../features/safe-room/SafeRoom'
import { forgetSavedRoomList } from '../features/safe-room/roomListMemory'
import LiveRoomDetail from '../features/safe-room/LiveRoomDetail'
import LiveHome from '../features/safe-room/LiveHome'
import type { RoomFilters } from '../features/safe-room/types'
import ContractReviewFlow from '../features/contract-review/ContractReviewFlow'
import type { ReportPreviewData } from '../features/contract-review/types'
import SavedContractsScreen from '../features/contracts/SavedContractsScreen'
import LiveContractsScreen from '../features/contracts/LiveContractsScreen'
import type { SavedContractRecord } from '../features/contracts/types'
import AccountScreen, { type RealAccountActions } from '../features/account/AccountScreen'
import type { AccountProfile, AccountRole } from '../features/account/types'
import LandlordDashboard from '../features/landlord/LandlordDashboard'
import CreateListingScreen from '../features/landlord/CreateListingScreen'
import LandlordRoomsScreen from '../features/landlord/LandlordRoomsScreen'
import type { LandlordDashboardPreviewData, LandlordNavigationDestination } from '../features/landlord/types'
import AdminModerationScreen from '../features/admin/AdminModerationScreen'
import NotificationCenter from '../features/notifications/NotificationCenter'
import type { NotificationDestination, NotificationItem, NotificationsByRole } from '../features/notifications/types'
import shield from '../assets/safenest-shield.svg'
import house from '../assets/safenest-house.svg'
import wordmark from '../assets/safenest-word.svg'
import check from '../assets/safenest-check.svg'

function SafeNestMark() {
  return (
    <div className="brand" role="img" aria-label="SafeNest">
      <img className="brand__word" src={wordmark} width="167" height="31" alt="" />
      <img className="brand__shield" src={shield} width="60" height="72" alt="" />
      <img className="brand__house" src={house} width="58" height="72" alt="" />
    </div>
  )
}

function Splash() {
  return (
    <main className="splash" aria-label="SafeNest AI">
      <section className="splash__center" aria-label="SafeNest">
        <SafeNestMark />
        <p className="splash__tagline" aria-label="Thuê trọ an tâm. Hợp đồng minh bạch">
          Thuê trọ an tâm
          <span className="splash__dot" aria-hidden="true" />
          <span className="splash__tagline-rest">Hợp đồng minh bạch</span>
        </p>
        <img className="splash__check" src={check} width="15" height="15" alt="" />
      </section>
      <footer className="splash__footer">
        <p className="splash__footer-copy">Ứng dụng tìm trọ an toàn cho mọi người</p>
        <p className="splash__version">v1.0.0</p>
      </footer>
    </main>
  )
}

const TENANT_SCREENS = new Set<Screen>(['home', 'safe-room', 'ai-review', 'contracts', 'room-detail'])

/** Supabase reports a bad/expired email link in the URL fragment. Only a fixed message is shown; the fragment is never echoed. */
function readLinkError(): string {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ''))
  return params.has('error_code') || params.has('error') ? 'Liên kết đã hết hạn hoặc không hợp lệ. Hãy yêu cầu liên kết mới.' : ''
}

const NOTICE_TEXT = {
  session_expired: 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.',
  session_unreadable: 'Không đọc được phiên đăng nhập. Vui lòng đăng nhập lại.',
} as const

const landlordDestinationByScreen: Partial<Record<Screen, LandlordNavigationDestination>> = {
  'landlord-home': 'home', 'landlord-rooms': 'rooms', 'landlord-create-listing': 'create-listing',
}
const landlordScreenByDestination: Record<LandlordNavigationDestination, Screen> = {
  home: 'landlord-home', rooms: 'landlord-rooms', 'create-listing': 'landlord-create-listing', account: 'account',
}

const LISTING_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** `?listing=<uuid>` of the landlord editor; anything that is not a UUID is ignored. */
function readListingParam(): string | null {
  const value = new URLSearchParams(window.location.search).get('listing')
  return value && LISTING_ID.test(value) ? value : null
}

/** The query string without `listing`, so the editor's identity never follows the person to another screen. */
function searchWithoutListing(): string {
  const params = new URLSearchParams(window.location.search)
  params.delete('listing')
  const text = params.toString()
  return text ? `?${text}` : ''
}

type RoomOrigin = 'home' | 'search-results'

function roomNavigationState(): { origin: RoomOrigin; scrollY: number } {
  const state: unknown = window.history.state
  if (typeof state === 'object' && state !== null && 'roomOrigin' in state &&
    (state.roomOrigin === 'home' || state.roomOrigin === 'search-results')) {
    return { origin: state.roomOrigin, scrollY: 'scrollY' in state && typeof state.scrollY === 'number' ? state.scrollY : 0 }
  }
  return { origin: 'search-results', scrollY: 0 }
}

function currentRoomId(): string {
  const pathId = window.location.pathname.slice('/rooms/'.length)
  try { return decodeURIComponent(pathId) } catch { return pathId }
}

/** The listing id of a real `/rooms/<id>` address, lower case as the backend writes it; '' when the address is not a room. */
function liveRoomId(): string {
  return isRoomPath(window.location.pathname) ? currentRoomId().toLowerCase() : ''
}

/** True when the real room page was opened from a list in this tab, so "back" can be the browser's own back. */
function openedFromList(): boolean {
  const state: unknown = window.history.state
  return typeof state === 'object' && state !== null && 'liveRoom' in state
}

function App() {
  const { state: auth, controller } = useAuth()
  // Re-render on back/forward even when the screen stays the same (one room to another).
  const [, setHistoryTick] = useState(0)
  const [linkError] = useState(readLinkError)
  // The screen the person asked for (button or URL). What is SHOWN is decided by `resolveScreen` below.
  const [requested, setRequested] = useState<Screen>(() => (linkError ? 'forgot-password' : screenForPath(window.location.pathname) ?? 'splash'))
  const [initialScreen] = useState<Screen>(requested)
  const [lastOnboardingSlide, setLastOnboardingSlide] = useState(0)
  const [registerBackTarget, setRegisterBackTarget] = useState<'onboarding' | 'login'>('login')
  const [pendingEmail, setPendingEmail] = useState('')
  // The role view picked this session. Keyed by user so it can never reach another account; the backend decides the roles.
  const [roleChoice, setRoleChoice] = useState<{ userId: string; role: ShellRole } | null>(null)
  const [selectedRole, setSelectedRole] = useState<Role | null>(getPreviewRole)
  // Development-preview data (mock). Loaded only when `frontendPreviewEnabled`; never mixed with real API data.
  const [savedContracts, setSavedContracts] = useState<SavedContractRecord[]>([])
  const [previewProfile, setPreviewProfile] = useState<AccountProfile | null>(null)
  const [previewProfileLoading, setPreviewProfileLoading] = useState(frontendPreviewEnabled)
  const [landlordData, setLandlordData] = useState<LandlordDashboardPreviewData>({ listings: [], notices: [], verificationStatus: 'unverified' })
  const [landlordNotice, setLandlordNotice] = useState('')
  const [editingListingId, setEditingListingId] = useState<string | null>(readListingParam)
  // The filter chosen on Home (search box or quick category) that SafeRoom starts with; dropped when another screen is opened.
  const [homeFilters, setHomeFilters] = useState<{ userId: string | null; filters: RoomFilters } | null>(null)
  const [showNotifications, setShowNotifications] = useState(false)
  const [notificationsByRole, setNotificationsByRole] = useState<NotificationsByRole>({ tenant: [], landlord: [] })
  const [readNotificationIdsByContext, setReadNotificationIdsByContext] = useState<Record<string, string[]>>({})

  const signedIn = auth.status === 'signed_in'
  // A real session switches the preview off completely: fixture screens and data exist for signed-out development only.
  const previewActive = frontendPreviewEnabled && !signedIn
  const userId = auth.user?.id ?? null
  const backendProfile = auth.account?.status === 'ready' ? auth.account.profile : null
  const roles = backendProfile?.roles ?? []
  useEffect(() => { forgetSavedRoomList() }, [userId])
  const preferredRole = roleChoice !== null && roleChoice.userId === userId ? roleChoice.role : null
  const guardAccount: GuardAccount = auth.account === null ? null
    : auth.account.status === 'ready' ? { status: 'ready', roles }
      : { status: auth.account.status }
  // `requested` can outlive its address: a lost session rewrites /rooms/<id> to '/', and a room page without an id would only say "not found".
  const askedFor: Screen = requested === 'room-detail' && !isRoomPath(window.location.pathname) ? 'onboarding' : requested
  const resolved = resolveScreen({ requested: askedFor, status: auth.status, recovery: auth.recovery, account: guardAccount, preferredRole, previewEnabled: frontendPreviewEnabled })
  // After an involuntary sign-out the person lands on the login screen, which says why.
  const screen = auth.notice && resolved.screen === 'onboarding' ? 'login' : resolved.screen

  // The role view that matches the screen being shown (the guard already checked the roles), else the user's active role.
  const activeRole = activeRoleOf(roles, preferredRole)
  const viewRole: ShellRole = screen.startsWith('landlord-') ? 'landlord' : TENANT_SCREENS.has(screen as Screen) ? 'tenant' : activeRole ?? 'tenant'
  const profile: AccountProfile | null = signedIn
    ? backendProfile && {
      fullName: backendProfile.full_name ?? '', phone: backendProfile.phone ?? '', email: auth.user?.email ?? '',
      schoolOrArea: '', dateOfBirth: '', gender: 'other', avatarDataUrl: null, role: viewRole,
      sharePhone: backendProfile.phone_sharing_consent_at !== null,
    }
    : previewProfile
  const profileLoading = signedIn ? false : previewProfileLoading
  const currentRole: AccountRole = profile?.role ?? selectedRole ?? 'tenant'
  const notificationContext = `${currentRole}:${profile?.email.trim().toLowerCase() || 'current-account'}`
  const currentNotifications = notificationsByRole[currentRole]
  const currentReadIds = new Set(readNotificationIdsByContext[notificationContext] ?? [])
  const unreadNotificationCount = currentNotifications.reduce((count, item) => count + (currentReadIds.has(item.id) ? 0 : 1), 0)

  function openRoom(roomId: string, origin: RoomOrigin) {
    if (!frontendPreviewEnabled || !roomId.trim()) return
    window.history.pushState({ roomOrigin: origin, scrollY: window.scrollY }, '', `/rooms/${encodeURIComponent(roomId)}${window.location.search}`)
    setRequested('room-detail')
    window.scrollTo(0, 0)
  }

  // Real room page: its id goes in the address bar, so refresh, a shared link and the back button work.
  function openLiveRoom(listingId: string) {
    window.history.pushState({ liveRoom: true }, '', `/rooms/${encodeURIComponent(listingId)}`)
    controller.dismissNotice()
    setRequested('room-detail')
    window.scrollTo(0, 0)
  }

  // Home's search box and quick categories: SafeRoom opens with that filter in its own filter state (no second search system).
  function searchFromHome(filters: RoomFilters) {
    goTo('safe-room')
    setHomeFilters({ userId: userId ?? null, filters })
  }

  function returnFromLiveRoom() {
    if (openedFromList()) window.history.back() // the list is still the previous entry (also after a refresh)
    else goTo('safe-room')
  }

  function returnFromRoom() {
    const { origin, scrollY } = roomNavigationState()
    const path = origin === 'home' ? '/home' : '/search/results'
    window.history.replaceState(null, '', `${path}${window.location.search}`)
    setRequested(origin)
    window.requestAnimationFrame(() => window.scrollTo(0, scrollY))
  }

  // Navigation to a signed-in screen: one history entry per screen so the browser back button keeps working.
  // The guard decides what is actually shown for the screen asked for.
  function goTo(next: Screen) {
    const path = pathByScreen[next]
    if (path && (window.location.pathname !== path || readListingParam())) window.history.pushState(null, '', `${path}${searchWithoutListing()}`)
    setEditingListingId(null)
    setHomeFilters(null) // searchFromHome sets it again right after (the two updates batch)
    if (signedIn && userId) {
      const role = next.startsWith('landlord-') ? 'landlord' : TENANT_SCREENS.has(next) ? 'tenant' : next === 'account' ? viewRole : null
      if (role) setRoleChoice({ userId, role })
    }
    controller.dismissNotice()
    setShowNotifications(false)
    setRequested(next)
    window.scrollTo(0, 0)
  }

  // Opens a stored review by id: the id goes in the address bar, so refresh and the back button keep working.
  function openStoredReview(reviewId: string) {
    window.history.pushState(null, '', `/ai-review?review=${encodeURIComponent(reviewId)}`)
    goTo('ai-review')
  }

  // Opens a listing of the signed-in landlord in the editor: its id goes in the address bar, so refresh and back keep working.
  function openListing(listingId: string) {
    window.history.pushState(null, '', `${pathByScreen['landlord-create-listing']}?listing=${encodeURIComponent(listingId)}`)
    setEditingListingId(listingId)
    controller.dismissNotice()
    setRequested('landlord-create-listing')
    window.scrollTo(0, 0)
  }

  // The editor reports the listing it created (or cleared): keep the address bar equal to it without adding history entries.
  function changeEditingListing(listingId: string | null) {
    setEditingListingId(listingId)
    window.history.replaceState(window.history.state, '', `${window.location.pathname}${listingId ? `?listing=${encodeURIComponent(listingId)}` : searchWithoutListing()}`)
  }

  // Pre-login screens have no URL of their own.
  function showAuthScreen(next: Screen) {
    controller.dismissNotice()
    setRequested(next)
  }

  useEffect(() => {
    if (linkError) window.history.replaceState(null, '', window.location.pathname + window.location.search) // drop the fragment
    if (!frontendPreviewEnabled) clearPreviewRole()
    if (initialScreen !== 'splash') return
    const timer = window.setTimeout(() => setRequested((current) => (current === 'splash' ? 'onboarding' : current)), 1800)
    return () => window.clearTimeout(timer)
  }, [initialScreen, linkError])

  useEffect(() => {
    function handleHistoryChange() {
      setHistoryTick((tick) => tick + 1)
      setShowNotifications(false)
      setEditingListingId(readListingParam())
      const next = screenForPath(window.location.pathname)
      // A path without a screen is the public entry; the guard sends signed-in users to their landing screen.
      setRequested((current) => next ?? (pathByScreen[current] || current === 'room-detail' ? 'onboarding' : current))
    }
    window.addEventListener('popstate', handleHistoryChange)
    return () => window.removeEventListener('popstate', handleHistoryChange)
  }, [])

  // Keep the address bar equal to the screen the guard shows (a deep link to a screen the person may not open is corrected).
  useEffect(() => {
    if (resolved.path !== null && window.location.pathname !== resolved.path) {
      window.history.replaceState(window.history.state, '', `${resolved.path}${window.location.search}`)
    }
  }, [resolved.path])

  useEffect(() => {
    // The literal DEV check lets the bundler drop this whole block (and every mock-data chunk) from production builds.
    if (!import.meta.env.DEV || !frontendPreviewEnabled || signedIn) return
    let active = true
    void Promise.all([
      import('../features/contracts/devSavedContracts'),
      import('../features/contract-review/devPreviewData'),
      import('../features/account/devProfile'),
      import('../features/landlord/devData'),
      import('../features/notifications/devData'),
    ]).then(([savedModule, reportModule, profileModule, landlordModule, notificationModule]) => {
      if (active) {
        // The preview role is the one picked in the preview (or implied by a landlord deep link), never an API value.
        const previewRole: Role = getPreviewRole() ?? (initialScreen.startsWith('landlord-') ? 'landlord' : 'tenant')
        savePreviewRole(previewRole)
        setSelectedRole(previewRole)
        setSavedContracts(savedModule.createDevSavedContracts(reportModule.default.report))
        setPreviewProfile({ ...profileModule.createDevProfile(), role: previewRole })
        setPreviewProfileLoading(false)
        setLandlordData(landlordModule.createDevLandlordDashboardData())
        setNotificationsByRole(notificationModule.createDevNotificationsByRole())
      }
    })
    return () => { active = false }
  }, [initialScreen, signedIn])

  function navigateFromBottom(destination: SafeRoomNavigationDestination) {
    goTo(destination)
  }

  function navigateLandlord(destination: LandlordNavigationDestination) {
    setLandlordNotice('')
    goTo(landlordScreenByDestination[destination])
  }

  function updatePreviewProfile(updated: AccountProfile) {
    if (signedIn) return // a real profile changes only through the backend (see `realAccount`)
    const roleChanged = previewProfile !== null && previewProfile.role !== updated.role
    setPreviewProfile(updated)
    if (roleChanged) {
      setSelectedRole(updated.role)
      savePreviewRole(updated.role)
      // A role switch lands on that role's default screen (tenant: SafeRoom, landlord: dashboard).
      goTo(updated.role === 'landlord' ? 'landlord-home' : 'safe-room')
    }
  }

  function clearUserState() {
    setShowNotifications(false)
    setLandlordNotice('')
    setPendingEmail('')
    setRoleChoice(null)
  }

  async function signOut(): Promise<string | void> {
    const result = await controller.signOut()
    if (!result.ok) return result.message
    clearUserState()
    setRequested('onboarding')
  }

  const realAccount: RealAccountActions | undefined = signedIn && userId
    ? {
      ownedRoles: roles.filter((role): role is ShellRole => role === 'tenant' || role === 'landlord'),
      onSwitchRole: (role) => goTo(role === 'landlord' ? 'landlord-home' : 'safe-room'),
      onActivateRole: async (role) => {
        const result = await controller.activateRole(role)
        if (!result.ok) return result.message
        goTo(role === 'landlord' ? 'landlord-home' : 'safe-room')
      },
      onSaveProfile: async (patch) => {
        const result = await controller.updateProfile(patch)
        if (!result.ok) return result.message
      },
      onSignOut: signOut,
      onOpenModeration: roles.includes('admin') ? () => goTo('admin-moderation') : undefined,
    }
    : undefined

  function openNotifications() {
    if (previewActive) setShowNotifications(true)
    else setLandlordNotice('Trung tâm thông báo chưa được kết nối với dịch vụ thật.')
  }

  function markNotificationRead(id: string) {
    if (!currentNotifications.some((item) => item.id === id)) return
    setReadNotificationIdsByContext((current) => {
      const existing = current[notificationContext] ?? []
      return existing.includes(id) ? current : { ...current, [notificationContext]: [...existing, id] }
    })
  }

  function markAllNotificationsRead() {
    setReadNotificationIdsByContext((current) => ({
      ...current,
      [notificationContext]: [...new Set([...(current[notificationContext] ?? []), ...currentNotifications.map((item) => item.id)])],
    }))
  }

  function openNotificationDestination(item: NotificationItem) {
    const destination = item.destination
    if (!destination || destination.role !== currentRole) return
    markNotificationRead(item.id)
    navigateNotificationDestination(destination)
  }

  function navigateNotificationDestination(destination: NotificationDestination) {
    if (destination.role === 'tenant') {
      navigateFromBottom(destination.screen)
      return
    }
    navigateLandlord(destination.screen)
  }

  async function saveDevPreviewReport(report: ReportPreviewData) {
    if (!import.meta.env.DEV || !previewActive) return
    const { createDevSavedReviewRecord } = await import('../features/contracts/devSavedContracts')
    const record = createDevSavedReviewRecord(report)
    setSavedContracts((current) => current.some((saved) => saved.id === record.id) ? current : [record, ...current])
    goTo('contracts')
  }

  if (screen === 'splash') return <Splash />
  if (screen === 'session-loading') return <SessionLoading onSignOut={() => { void signOut() }} />
  if (screen === 'account-error') {
    return (
      <AccountError
        httpStatus={auth.account?.status === 'error' ? auth.account.httpStatus : 0}
        code={auth.account?.status === 'error' ? auth.account.code : undefined}
        onRetry={() => { void controller.refreshAccount() }}
        onSignOut={() => { void signOut() }}
      />
    )
  }
  if (previewActive && showNotifications) {
    return (
      <NotificationCenter
        role={currentRole}
        notifications={currentNotifications}
        readIds={currentReadIds}
        preview
        onBack={() => setShowNotifications(false)}
        onMarkRead={markNotificationRead}
        onMarkAllRead={markAllNotificationsRead}
        onOpenDestination={openNotificationDestination}
      />
    )
  }
  // Fixture-backed screens (home/search/rooms) exist only in the signed-out development preview.
  const previewNavigate = previewActive ? navigateFromBottom : undefined
  const tenantNavigation: SafeRoomNavigationDestination[] = ['home', 'contracts', 'account']
  // A real session gets the Home with backend rooms; the fixture Home is the signed-out preview's.
  if (screen === 'home' && !previewActive) return <LiveHome onNavigate={navigateFromBottom} onOpenRoom={openLiveRoom} onSearch={searchFromHome} />
  if (screen === 'home') return <PreviewHomePage onNavigate={previewNavigate} onOpenNotifications={previewActive ? openNotifications : undefined} onOpenRoom={(roomId) => openRoom(roomId, 'home')} onOpenSearch={() => {
    window.history.pushState(null, '', `/search${window.location.search}`)
    setRequested('search')
  }} onShowResults={() => {
    window.history.pushState(null, '', `/search/results${window.location.search}`)
    setRequested('search-results')
  }} />
  if (screen === 'search') return <SearchPage onNavigate={previewNavigate} onBack={() => {
    window.history.pushState(null, '', `/home${window.location.search}`)
    setRequested('home')
  }} onResults={() => {
    window.history.pushState(null, '', `/search/results${window.location.search}`)
    setRequested('search-results')
  }} />
  if (screen === 'search-results') return <SearchResultsPage onNavigate={previewNavigate} onBack={() => {
    window.history.pushState(null, '', `/search${window.location.search}`)
    setRequested('search')
  }} onHome={() => {
    window.history.pushState(null, '', `/home${window.location.search}`)
    setRequested('home')
  }} onOpenRoom={(roomId) => openRoom(roomId, 'search-results')} />
  // The fixture page exists only in the signed-out preview; a real session gets the room from the API.
  if (screen === 'room-detail' && previewActive) return <RoomDetailPage roomId={currentRoomId()} backDestination={roomNavigationState().origin} onBack={returnFromRoom} />
  if (screen === 'room-detail') return <LiveRoomDetail listingId={liveRoomId()} userId={userId} onBack={returnFromLiveRoom} onOpenList={() => goTo('safe-room')} />
  if (screen === 'safe-room') {
    return <SafeRoom activeDestination="safe-room" enabledDestinations={tenantNavigation} onNavigate={navigateFromBottom} onOpenRoom={previewActive ? undefined : openLiveRoom} initialFilters={homeFilters && homeFilters.userId === (userId ?? null) ? homeFilters.filters : undefined} />
  }
  if (screen === 'ai-review') return <ContractReviewFlow preview={previewActive} onBack={() => goTo('safe-room')} onSavePreviewReport={saveDevPreviewReport} />
  if (screen === 'contracts' && !previewActive) {
    // A real session shows the user's real history from the API; the fixture list only ever exists in the signed-out preview.
    return <LiveContractsScreen onNavigate={navigateFromBottom} onOpenReview={openStoredReview} />
  }
  if (screen === 'contracts') {
    return (
      <SavedContractsScreen
        records={savedContracts}
        preview={previewActive}
        onRemove={(recordId) => setSavedContracts((current) => current.filter((record) => record.id !== recordId))}
        onNavigate={navigateFromBottom}
      />
    )
  }
  if (screen === 'account') {
    return (
      <AccountScreen
        onNavigate={navigateFromBottom}
        profile={profile}
        profileLoading={profileLoading}
        onProfileChange={updatePreviewProfile}
        landlordMode={profile?.role === 'landlord'}
        onLandlordNavigate={navigateLandlord}
        onOpenNotifications={openNotifications}
        real={realAccount}
      />
    )
  }
  const landlordDestination = landlordDestinationByScreen[screen]
  if (landlordDestination) {
    if (profile?.role !== 'landlord') {
      // Preview only (the guard never gives a real account a landlord screen without the role): never show landlord data to a tenant preview.
      return profileLoading
        ? <main role="status" aria-live="polite">Đang tải dữ liệu xem thử…</main>
        : <SafeRoom activeDestination="safe-room" enabledDestinations={tenantNavigation} onNavigate={navigateFromBottom} />
    }
    if (landlordDestination === 'rooms') {
      return <LandlordRoomsScreen data={landlordData} activeDestination={landlordDestination} onNavigate={navigateLandlord} preview={previewActive} userId={userId} onOpenListing={openListing} />
    }
    if (landlordDestination === 'create-listing') {
      // key: a different signed-in user gets a fresh editor (never the previous user's form, photos or listing id).
      return <CreateListingScreen key={userId ?? 'signed-out'} activeDestination={landlordDestination} onNavigate={navigateLandlord} listingId={editingListingId} userId={userId} onListingIdChange={changeEditingListing} preview={previewActive} />
    }
    return (
      <LandlordDashboard
        profile={profile}
        data={landlordData}
        activeDestination={landlordDestination}
        onNavigate={navigateLandlord}
        notice={landlordNotice}
        onDismissNotice={() => setLandlordNotice('')}
        unreadNotificationCount={unreadNotificationCount}
        onOpenNotifications={openNotifications}
        preview={previewActive}
        userId={userId}
      />
    )
  }
  if (screen === 'login') {
    return <Login
      notice={auth.notice ? NOTICE_TEXT[auth.notice] : undefined}
      onBack={() => showAuthScreen('onboarding')}
      onForgotPassword={() => showAuthScreen('forgot-password')}
      onRegister={() => {
        setRegisterBackTarget('login')
        showAuthScreen('register')
      }}
      onSignIn={(email, password) => controller.signIn(email, password)}
    />
  }
  if (screen === 'forgot-password') {
    return <ForgotPassword notice={linkError} onBack={() => showAuthScreen('login')} onRequestReset={(email) => controller.requestPasswordReset(email)} />
  }
  if (screen === 'register') {
    return <Register
      onSubmit={async (values) => {
        const result = await controller.signUp({ email: values.email, password: values.password, fullName: values.fullName, phone: values.phone })
        // No session means the email must be confirmed first: the person is NOT signed in.
        if (result.ok && !result.value.sessionCreated) {
          setPendingEmail(values.email.trim())
          showAuthScreen('confirm-email')
        }
        return result
      }}
      onBack={() => showAuthScreen(registerBackTarget)}
      onLogin={() => showAuthScreen('login')}
    />
  }
  if (screen === 'confirm-email') return <ConfirmEmail email={pendingEmail} onLogin={() => showAuthScreen('login')} />
  if (screen === 'reset-password') {
    return <ResetPassword
      onSubmit={async (password) => {
        const result = await controller.updatePassword(password)
        if (result.ok) setRequested('login') // the guard sends a signed-in person to their landing screen
        return result
      }}
      onCancel={() => { void signOut().then(() => setRequested('login')) }}
    />
  }
  if (screen === 'role-selection') {
    return <RoleSelection
      selectedRole={preferredRole ?? (signedIn ? null : selectedRole)}
      onRoleChange={(role) => {
        if (userId) setRoleChoice({ userId, role })
      }}
      backLabel="Đăng xuất và quay lại"
      onBack={() => { void signOut() }}
      onComplete={async (role) => {
        const result = await controller.activateRole(role)
        if (!result.ok) return result.message
        goTo(landingFor([role], role))
      }}
    />
  }
  // The guard shows this screen only to a signed-in account with the admin role; the backend authorises every call anyway.
  if (screen === 'admin-moderation' && signedIn && roles.includes('admin')) {
    const hasApp = roles.includes('tenant') || roles.includes('landlord')
    return <AdminModerationScreen onSignOut={signOut} onBackToApp={hasApp ? () => goTo(landingFor(roles, preferredRole)) : undefined} />
  }

  return (
    <Onboarding
      initialSlide={lastOnboardingSlide}
      onLogin={(slideIndex) => {
        setLastOnboardingSlide(slideIndex)
        showAuthScreen('login')
      }}
      onRegister={(slideIndex) => {
        setLastOnboardingSlide(slideIndex)
        setRegisterBackTarget('onboarding')
        showAuthScreen('register')
      }}
    />
  )
}

export default App
