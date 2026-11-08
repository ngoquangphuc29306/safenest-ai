import { useEffect, useState } from 'react'
import '../App.css'
import Onboarding from './Onboarding'
import Login from './Login'
import Register, { type RegisterValues } from './Register'
import RoleSelection, { type Role } from './RoleSelection'
import ForgotPassword from './ForgotPassword'
import HomePage from './HomePage'
import SearchPage from './SearchPage'
import SearchResultsPage from './SearchResultsPage'
import RoomDetailPage from './RoomDetailPage'
import { clearPreviewRole, frontendPreviewEnabled, getPreviewRole, savePreviewRole } from './frontendPreview'
import SafeRoom, { type SafeRoomNavigationDestination } from '../features/safe-room/SafeRoom'
import ContractReviewFlow from '../features/contract-review/ContractReviewFlow'
import type { ReportPreviewData } from '../features/contract-review/types'
import SavedContractsScreen from '../features/contracts/SavedContractsScreen'
import type { SavedContractRecord } from '../features/contracts/types'
import AccountScreen from '../features/account/AccountScreen'
import type { AccountProfile, AccountRole } from '../features/account/types'
import LandlordDashboard from '../features/landlord/LandlordDashboard'
import CreateListingScreen from '../features/landlord/CreateListingScreen'
import LandlordRoomsScreen from '../features/landlord/LandlordRoomsScreen'
import type { LandlordDashboardPreviewData, LandlordNavigationDestination } from '../features/landlord/types'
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

type Screen =
  | 'splash' | 'onboarding' | 'login' | 'register' | 'role-selection' | 'forgot-password'
  | 'home' | 'search' | 'search-results' | 'room-detail'
  | 'safe-room' | 'ai-review' | 'contracts' | 'account'
  | 'landlord-home' | 'landlord-rooms' | 'landlord-create-listing'

// Screens behind the signed-in area. There is no real authentication yet, so they are reachable ONLY in the development
// preview (`frontendPreviewEnabled`, which grants no API permission); a production build stops at onboarding/login/register.
const previewScreenPaths: Record<string, Screen> = {
  '/home': 'home',
  '/search': 'search',
  '/search/results': 'search-results',
  '/safe-room': 'safe-room',
  '/ai-review': 'ai-review',
  '/contracts': 'contracts',
  '/account': 'account',
  '/landlord': 'landlord-home',
  '/landlord/rooms': 'landlord-rooms',
  '/landlord/create-listing': 'landlord-create-listing',
}
const pathByScreen = Object.fromEntries(Object.entries(previewScreenPaths).map(([path, screen]) => [screen, path])) as Partial<Record<Screen, string>>
const isRoomPath = (path: string) => /^\/rooms\/[^/]+$/.test(path)
const isPreviewPath = (path: string) => Object.hasOwn(previewScreenPaths, path) || isRoomPath(path)
const isPreviewScreen = (screen: Screen) => screen === 'room-detail' || Object.hasOwn(pathByScreen, screen)

function previewScreenForPath(path: string): Screen | null {
  if (!frontendPreviewEnabled) return null
  if (isRoomPath(path)) return 'room-detail'
  return Object.hasOwn(previewScreenPaths, path) ? previewScreenPaths[path] : null
}

const landlordDestinationByScreen: Partial<Record<Screen, LandlordNavigationDestination>> = {
  'landlord-home': 'home', 'landlord-rooms': 'rooms', 'landlord-create-listing': 'create-listing',
}
const landlordScreenByDestination: Record<LandlordNavigationDestination, Screen> = {
  home: 'landlord-home', rooms: 'landlord-rooms', 'create-listing': 'landlord-create-listing', account: 'account',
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

function App() {
  const [initialScreen] = useState<Screen>(() => previewScreenForPath(window.location.pathname) ?? 'splash')
  const [screen, setScreen] = useState<Screen>(initialScreen)
  const [lastOnboardingSlide, setLastOnboardingSlide] = useState(0)
  const [registerBackTarget, setRegisterBackTarget] = useState<'onboarding' | 'login'>('login')
  const [registerValues, setRegisterValues] = useState<RegisterValues>({
    fullName: '', email: '', phone: '', password: '', confirmPassword: '',
  })
  const [selectedRole, setSelectedRole] = useState<Role | null>(getPreviewRole)
  // Development-preview data (mock). Loaded only when `frontendPreviewEnabled`; never mixed with real API data.
  const [savedContracts, setSavedContracts] = useState<SavedContractRecord[]>([])
  const [profile, setProfile] = useState<AccountProfile | null>(null)
  const [profileLoading, setProfileLoading] = useState(frontendPreviewEnabled)
  const [landlordData, setLandlordData] = useState<LandlordDashboardPreviewData>({ listings: [], notices: [], verificationStatus: 'unverified' })
  const [landlordNotice, setLandlordNotice] = useState('')
  const [showNotifications, setShowNotifications] = useState(false)
  const [notificationsByRole, setNotificationsByRole] = useState<NotificationsByRole>({ tenant: [], landlord: [] })
  const [readNotificationIdsByContext, setReadNotificationIdsByContext] = useState<Record<string, string[]>>({})
  const currentRole: AccountRole = profile?.role ?? selectedRole ?? 'tenant'
  const notificationContext = `${currentRole}:${profile?.email.trim().toLowerCase() || 'current-account'}`
  const currentNotifications = notificationsByRole[currentRole]
  const currentReadIds = new Set(readNotificationIdsByContext[notificationContext] ?? [])
  const unreadNotificationCount = currentNotifications.reduce((count, item) => count + (currentReadIds.has(item.id) ? 0 : 1), 0)

  function openRoom(roomId: string, origin: RoomOrigin) {
    if (!frontendPreviewEnabled || !roomId.trim()) return
    window.history.pushState({ roomOrigin: origin, scrollY: window.scrollY }, '', `/rooms/${encodeURIComponent(roomId)}${window.location.search}`)
    setScreen('room-detail')
    window.scrollTo(0, 0)
  }

  function returnFromRoom() {
    const { origin, scrollY } = roomNavigationState()
    const path = origin === 'home' ? '/home' : '/search/results'
    window.history.replaceState(null, '', `${path}${window.location.search}`)
    setScreen(origin)
    window.requestAnimationFrame(() => window.scrollTo(0, scrollY))
  }

  // Preview-only navigation to a signed-in screen: one history entry per screen so the browser back button keeps working.
  function goTo(next: Screen) {
    if (!frontendPreviewEnabled) return
    const path = pathByScreen[next]
    if (path && window.location.pathname !== path) window.history.pushState(null, '', `${path}${window.location.search}`)
    setShowNotifications(false)
    setScreen(next)
    window.scrollTo(0, 0)
  }

  useEffect(() => {
    if (previewScreenForPath(window.location.pathname)) return
    if (!frontendPreviewEnabled) {
      clearPreviewRole()
      if (isPreviewPath(window.location.pathname)) window.history.replaceState(null, '', '/')
    }
    const timer = window.setTimeout(() => setScreen('onboarding'), 1800)
    return () => window.clearTimeout(timer)
  }, [])

  useEffect(() => {
    function handleHistoryChange() {
      setShowNotifications(false)
      const next = previewScreenForPath(window.location.pathname)
      if (next) setScreen(next)
      else setScreen((current) => isPreviewScreen(current) ? 'role-selection' : current)
    }
    window.addEventListener('popstate', handleHistoryChange)
    return () => window.removeEventListener('popstate', handleHistoryChange)
  }, [])

  useEffect(() => {
    // The literal DEV check lets the bundler drop this whole block (and every mock-data chunk) from production builds.
    if (!import.meta.env.DEV || !frontendPreviewEnabled) return
    let active = true
    void Promise.all([
      import('../features/contracts/devSavedContracts'),
      import('../features/contract-review/devPreviewData'),
      import('../features/account/devProfile'),
      import('../features/landlord/devData'),
      import('../features/notifications/devData'),
    ]).then(([savedModule, reportModule, profileModule, landlordModule, notificationModule]) => {
      if (active) {
        // The preview role is the one picked on the role screen (or implied by a landlord deep link), never an API value.
        const previewRole: Role = getPreviewRole() ?? (initialScreen.startsWith('landlord-') ? 'landlord' : 'tenant')
        savePreviewRole(previewRole)
        setSelectedRole(previewRole)
        setSavedContracts(savedModule.createDevSavedContracts(reportModule.default.report))
        setProfile({ ...profileModule.createDevProfile(), role: previewRole })
        setProfileLoading(false)
        setLandlordData(landlordModule.createDevLandlordDashboardData())
        setNotificationsByRole(notificationModule.createDevNotificationsByRole())
      }
    })
    return () => { active = false }
  }, [initialScreen])

  function navigateFromBottom(destination: SafeRoomNavigationDestination) {
    goTo(destination)
  }

  function navigateLandlord(destination: LandlordNavigationDestination) {
    setLandlordNotice('')
    goTo(landlordScreenByDestination[destination])
  }

  function updateProfile(updated: AccountProfile) {
    const roleChanged = profile !== null && profile.role !== updated.role
    setProfile(updated)
    if (roleChanged) {
      setSelectedRole(updated.role)
      savePreviewRole(updated.role)
      // A role switch lands on that role's default screen (tenant: SafeRoom, landlord: dashboard), as before the merge.
      goTo(updated.role === 'landlord' ? 'landlord-home' : 'safe-room')
    }
  }

  function openNotifications() {
    setShowNotifications(true)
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
    if (!import.meta.env.DEV || !frontendPreviewEnabled) return
    const { createDevSavedReviewRecord } = await import('../features/contracts/devSavedContracts')
    const record = createDevSavedReviewRecord(report)
    setSavedContracts((current) => current.some((saved) => saved.id === record.id) ? current : [record, ...current])
    goTo('contracts')
  }

  if (screen === 'splash') return <Splash />
  if (frontendPreviewEnabled && showNotifications) {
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
  // The signed-in screens exist only in the development preview, so the search flow links to them only there.
  const previewNavigate = frontendPreviewEnabled ? navigateFromBottom : undefined
  if (screen === 'home') return <HomePage onNavigate={previewNavigate} onOpenNotifications={frontendPreviewEnabled ? openNotifications : undefined} onOpenRoom={(roomId) => openRoom(roomId, 'home')} onOpenSearch={() => {
    window.history.pushState(null, '', `/search${window.location.search}`)
    setScreen('search')
  }} onShowResults={() => {
    window.history.pushState(null, '', `/search/results${window.location.search}`)
    setScreen('search-results')
  }} />
  if (screen === 'search') return <SearchPage onNavigate={previewNavigate} onBack={() => {
    window.history.pushState(null, '', `/home${window.location.search}`)
    setScreen('home')
  }} onResults={() => {
    window.history.pushState(null, '', `/search/results${window.location.search}`)
    setScreen('search-results')
  }} />
  if (screen === 'search-results') return <SearchResultsPage onNavigate={previewNavigate} onBack={() => {
    window.history.pushState(null, '', `/search${window.location.search}`)
    setScreen('search')
  }} onHome={() => {
    window.history.pushState(null, '', `/home${window.location.search}`)
    setScreen('home')
  }} onOpenRoom={(roomId) => openRoom(roomId, 'search-results')} />
  if (screen === 'room-detail') return <RoomDetailPage roomId={currentRoomId()} backDestination={roomNavigationState().origin} onBack={returnFromRoom} />
  if (screen === 'safe-room') {
    return <SafeRoom activeDestination="safe-room" enabledDestinations={['home', 'contracts', 'account']} onNavigate={navigateFromBottom} />
  }
  if (screen === 'ai-review') return <ContractReviewFlow onBack={() => goTo('safe-room')} onSavePreviewReport={saveDevPreviewReport} />
  if (screen === 'contracts') {
    return (
      <SavedContractsScreen
        records={savedContracts}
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
        onProfileChange={updateProfile}
        landlordMode={profile?.role === 'landlord'}
        onLandlordNavigate={navigateLandlord}
        onOpenNotifications={openNotifications}
      />
    )
  }
  const landlordDestination = landlordDestinationByScreen[screen]
  if (landlordDestination) {
    if (profile?.role !== 'landlord') {
      // Profile still loading, or the stored preview role is not landlord: never show landlord data to a tenant preview.
      return profileLoading
        ? <main role="status" aria-live="polite">Đang tải dữ liệu xem thử…</main>
        : <SafeRoom activeDestination="safe-room" enabledDestinations={['home', 'contracts', 'account']} onNavigate={navigateFromBottom} />
    }
    if (landlordDestination === 'rooms') {
      return <LandlordRoomsScreen data={landlordData} activeDestination={landlordDestination} onNavigate={navigateLandlord} />
    }
    if (landlordDestination === 'create-listing') {
      return <CreateListingScreen activeDestination={landlordDestination} onNavigate={navigateLandlord} />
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
      />
    )
  }
  if (screen === 'login') return <Login onBack={() => setScreen('onboarding')} onForgotPassword={() => setScreen('forgot-password')} onRegister={() => {
    setRegisterBackTarget('login')
    setScreen('register')
  }} />
  if (screen === 'forgot-password') return <ForgotPassword onBack={() => setScreen('login')} />
  if (screen === 'register') return <Register
    values={registerValues}
    onValuesChange={setRegisterValues}
    onNext={() => setScreen('role-selection')}
    onBack={() => setScreen(registerBackTarget)}
    onLogin={() => setScreen('login')}
  />
  if (screen === 'role-selection') return <RoleSelection
    selectedRole={selectedRole}
    onRoleChange={(role) => {
      setSelectedRole(role)
      savePreviewRole(role)
    }}
    onBack={() => setScreen('register')}
    onComplete={(role) => {
      if (frontendPreviewEnabled) {
        savePreviewRole(role)
        setProfile((current) => current && { ...current, role })
        if (role === 'tenant') {
          window.history.pushState(null, '', '/home')
          setScreen('home')
        } else {
          goTo('landlord-home')
        }
        return
      }
      return 'Đã lưu lựa chọn trong phiên này. Chưa thể hoàn tất đăng ký vì xác thực và tích hợp vai trò chưa sẵn sàng.'
    }}
  />

  return (
    <Onboarding
      initialSlide={lastOnboardingSlide}
      onLogin={(slideIndex) => {
        setLastOnboardingSlide(slideIndex)
        setScreen('login')
      }}
      onRegister={(slideIndex) => {
        setLastOnboardingSlide(slideIndex)
        setRegisterBackTarget('onboarding')
        setScreen('register')
      }}
    />
  )
}

export default App
