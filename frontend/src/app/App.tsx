import { useEffect, useState } from 'react'
import '../App.css'
import Onboarding from './Onboarding'
import SafeRoom from '../features/safe-room/SafeRoom'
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

function App() {
  const [showOnboarding, setShowOnboarding] = useState(false)
  const [showSafeRoom, setShowSafeRoom] = useState(false)
  const [showContractReview, setShowContractReview] = useState(false)
  const [showContracts, setShowContracts] = useState(false)
  const [showAccount, setShowAccount] = useState(false)
  const [savedContracts, setSavedContracts] = useState<SavedContractRecord[]>([])
  const [profile, setProfile] = useState<AccountProfile | null>(null)
  const [profileLoading, setProfileLoading] = useState(import.meta.env.DEV)
  const [landlordData, setLandlordData] = useState<LandlordDashboardPreviewData>({ listings: [], notices: [], verificationStatus: 'unverified' })
  const [landlordDestination, setLandlordDestination] = useState<LandlordNavigationDestination>('home')
  const [landlordNotice, setLandlordNotice] = useState('')
  const [showNotifications, setShowNotifications] = useState(false)
  const [notificationsByRole, setNotificationsByRole] = useState<NotificationsByRole>({ tenant: [], landlord: [] })
  const [readNotificationIdsByContext, setReadNotificationIdsByContext] = useState<Record<string, string[]>>({})
  const currentRole: AccountRole = profile?.role ?? 'tenant'
  const notificationContext = `${currentRole}:${profile?.email.trim().toLowerCase() || 'current-account'}`
  const currentNotifications = notificationsByRole[currentRole]
  const currentReadIds = new Set(readNotificationIdsByContext[notificationContext] ?? [])
  const unreadNotificationCount = currentNotifications.reduce((count, item) => count + (currentReadIds.has(item.id) ? 0 : 1), 0)

  useEffect(() => {
    const timer = window.setTimeout(() => setShowOnboarding(true), 1800)
    return () => window.clearTimeout(timer)
  }, [])

  useEffect(() => {
    if (!import.meta.env.DEV) return
    let active = true
    void Promise.all([
      import('../features/contracts/devSavedContracts'),
      import('../features/contract-review/devPreviewData'),
      import('../features/account/devProfile'),
      import('../features/landlord/devData'),
      import('../features/notifications/devData'),
    ]).then(([savedModule, reportModule, profileModule, landlordModule, notificationModule]) => {
      if (active) {
        setSavedContracts(savedModule.createDevSavedContracts(reportModule.default.report))
        setProfile(profileModule.createDevProfile())
        setProfileLoading(false)
        setLandlordData(landlordModule.createDevLandlordDashboardData())
        setNotificationsByRole(notificationModule.createDevNotificationsByRole())
      }
    })
    return () => { active = false }
  }, [])

  function navigateFromBottom(destination: 'home' | 'safe-room' | 'ai-review' | 'contracts' | 'account') {
    if (destination === 'ai-review') {
      setShowAccount(false)
      setShowContracts(false)
      setShowContractReview(true)
    } else if (destination === 'contracts') {
      setShowAccount(false)
      setShowContractReview(false)
      setShowContracts(true)
    } else if (destination === 'account') {
      setShowContractReview(false)
      setShowContracts(false)
      setShowAccount(true)
    } else if (destination === 'safe-room') {
      setShowAccount(false)
      setShowContractReview(false)
      setShowContracts(false)
    } else if (destination === 'home') {
      setShowAccount(false)
      setShowContractReview(false)
      setShowContracts(false)
    }
  }

  function navigateLandlord(destination: LandlordNavigationDestination) {
    setLandlordDestination(destination)
    setShowContractReview(false)
    setShowContracts(false)
    if (destination === 'account') {
      setShowAccount(true)
      setLandlordNotice('')
      return
    }
    setShowAccount(false)
    if (destination === 'create-listing') {
      setLandlordNotice('')
      return
    }
    setLandlordNotice('')
  }

  function updateProfile(updated: AccountProfile) {
    const roleChanged = profile !== null && profile.role !== updated.role
    setProfile(updated)
    if (roleChanged) {
      setShowAccount(false)
      setShowNotifications(false)
      setShowContractReview(false)
      setShowContracts(false)
      setLandlordDestination('home')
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
    setShowNotifications(false)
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
    if (!import.meta.env.DEV) return
    const { createDevSavedReviewRecord } = await import('../features/contracts/devSavedContracts')
    const record = createDevSavedReviewRecord(report)
    setSavedContracts((current) => current.some((saved) => saved.id === record.id) ? current : [record, ...current])
    setShowContractReview(false)
    setShowContracts(true)
  }

  if (showSafeRoom) {
    if (showNotifications) {
      return (
        <NotificationCenter
          role={currentRole}
          notifications={currentNotifications}
          readIds={currentReadIds}
          preview={import.meta.env.DEV}
          onBack={() => setShowNotifications(false)}
          onMarkRead={markNotificationRead}
          onMarkAllRead={markAllNotificationsRead}
          onOpenDestination={openNotificationDestination}
        />
      )
    }
    if (showContractReview) {
      return <ContractReviewFlow onBack={() => setShowContractReview(false)} onSavePreviewReport={saveDevPreviewReport} />
    }
    if (showContracts) {
      return (
        <SavedContractsScreen
          records={savedContracts}
          onRemove={(recordId) => setSavedContracts((current) => current.filter((record) => record.id !== recordId))}
          onNavigate={navigateFromBottom}
        />
      )
    }
    if (showAccount) {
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
    if (profile?.role === 'landlord') {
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
    return (
      <SafeRoom
        activeDestination="safe-room"
        enabledDestinations={['contracts', 'account']}
        onNavigate={navigateFromBottom}
      />
    )
  }
  return showOnboarding ? <Onboarding onComplete={() => setShowSafeRoom(true)} /> : <Splash />
}

export default App
