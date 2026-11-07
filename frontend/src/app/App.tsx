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

const previewPaths = ['/home', '/search', '/search/results']
const isRoomPath = (path: string) => /^\/rooms\/[^/]+$/.test(path)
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
  const [screen, setScreen] = useState<'splash' | 'onboarding' | 'login' | 'register' | 'role-selection' | 'forgot-password' | 'home' | 'search' | 'search-results' | 'room-detail'>(frontendPreviewEnabled && isRoomPath(window.location.pathname) ? 'room-detail' : frontendPreviewEnabled && previewPaths.includes(window.location.pathname) ? window.location.pathname === '/search/results' ? 'search-results' : window.location.pathname.slice(1) as 'home' | 'search' : 'splash')
  const [lastOnboardingSlide, setLastOnboardingSlide] = useState(0)
  const [registerBackTarget, setRegisterBackTarget] = useState<'onboarding' | 'login'>('login')
  const [registerValues, setRegisterValues] = useState<RegisterValues>({
    fullName: '', email: '', phone: '', password: '', confirmPassword: '',
  })
  const [selectedRole, setSelectedRole] = useState<Role | null>(getPreviewRole)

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

  useEffect(() => {
    if (frontendPreviewEnabled && (previewPaths.includes(window.location.pathname) || isRoomPath(window.location.pathname))) return
    if (!frontendPreviewEnabled) {
      clearPreviewRole()
      if (previewPaths.includes(window.location.pathname) || isRoomPath(window.location.pathname)) window.history.replaceState(null, '', '/')
    }
    const timer = window.setTimeout(() => setScreen('onboarding'), 1800)
    return () => window.clearTimeout(timer)
  }, [])

  useEffect(() => {
    function handleHistoryChange() {
      if (frontendPreviewEnabled && window.location.pathname === '/home') setScreen('home')
      else if (frontendPreviewEnabled && window.location.pathname === '/search') setScreen('search')
      else if (frontendPreviewEnabled && window.location.pathname === '/search/results') setScreen('search-results')
      else if (frontendPreviewEnabled && isRoomPath(window.location.pathname)) setScreen('room-detail')
      else setScreen((current) => current === 'home' || current === 'search' || current === 'search-results' || current === 'room-detail' ? 'role-selection' : current)
    }
    window.addEventListener('popstate', handleHistoryChange)
    return () => window.removeEventListener('popstate', handleHistoryChange)
  }, [])

  if (screen === 'splash') return <Splash />
  if (screen === 'home') return <HomePage onOpenRoom={(roomId) => openRoom(roomId, 'home')} onOpenSearch={() => {
    window.history.pushState(null, '', `/search${window.location.search}`)
    setScreen('search')
  }} onShowResults={() => {
    window.history.pushState(null, '', `/search/results${window.location.search}`)
    setScreen('search-results')
  }} />
  if (screen === 'search') return <SearchPage onBack={() => {
    window.history.pushState(null, '', `/home${window.location.search}`)
    setScreen('home')
  }} onResults={() => {
    window.history.pushState(null, '', `/search/results${window.location.search}`)
    setScreen('search-results')
  }} />
  if (screen === 'search-results') return <SearchResultsPage onBack={() => {
    window.history.pushState(null, '', `/search${window.location.search}`)
    setScreen('search')
  }} onHome={() => {
    window.history.pushState(null, '', `/home${window.location.search}`)
    setScreen('home')
  }} onOpenRoom={(roomId) => openRoom(roomId, 'search-results')} />
  if (screen === 'room-detail') return <RoomDetailPage roomId={currentRoomId()} backDestination={roomNavigationState().origin} onBack={returnFromRoom} />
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
      if (frontendPreviewEnabled && role === 'tenant') {
        savePreviewRole(role)
        window.history.pushState(null, '', '/home')
        setScreen('home')
        return
      }
      if (frontendPreviewEnabled && role === 'landlord') return 'Chưa có trang chủ dành cho Chủ cho thuê để xem thử. Lựa chọn của bạn đã được giữ trong phiên này.'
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
