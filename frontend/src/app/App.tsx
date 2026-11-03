import { useEffect, useState } from 'react'
import '../App.css'
import Onboarding from './Onboarding'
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

  useEffect(() => {
    const timer = window.setTimeout(() => setShowOnboarding(true), 1800)
    return () => window.clearTimeout(timer)
  }, [])

  return showOnboarding ? <Onboarding /> : <Splash />
}

export default App
