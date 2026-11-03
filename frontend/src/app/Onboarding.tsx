import { useEffect, useState } from 'react'
import '../Onboarding.css'
import logoShield from '../assets/onboarding-logo-shield.svg'
import logoHouse from '../assets/onboarding-logo-house.svg'
import safeRoom from '../assets/onboarding-safe-room.svg'
import contract from '../assets/onboarding-contract.svg'
import roommates from '../assets/onboarding-roommates.svg'

const slides = [
  {
    image: safeRoom,
    imageClass: 'onboarding__art--safe-room',
    title: <>Tìm trọ an toàn, không<br />lo lừa đảo</>,
    description: <>100% phòng trọ được xác minh thực tế và<br />kiểm tra pháp lý trước khi đăng tải</>,
  },
  {
    image: contract,
    imageClass: 'onboarding__art--contract',
    title: <>Không sợ mất cọc<br />Hợp đồng rõ ràng</>,
    description: <>SafeNest bảo vệ tiền cọc của bạn, chỉ giải<br />ngân khi phòng nhận đúng cam kết</>,
  },
  {
    image: roommates,
    imageClass: 'onboarding__art--roommates',
    title: <>Kết nối ở ghép,<br />chia sẻ chi phí</>,
    description: <>Tìm bạn cùng phòng văn minh, chia đôi<br />tiền phòng, nhân đôi tiện ích</>,
  },
] as const

function OnboardingLogo() {
  return (
    <div className="onboarding__logo" role="img" aria-label="SafeNest">
      <span className="onboarding__logo-word"><span>afe</span><span>est</span></span>
      <img className="onboarding__logo-shield" src={logoShield} width="37" height="42" alt="" />
      <img className="onboarding__logo-house" src={logoHouse} width="36" height="42" alt="" />
    </div>
  )
}

function Onboarding() {
  const [activeSlide, setActiveSlide] = useState(0)
  const [notice, setNotice] = useState('')

  useEffect(() => {
    if (activeSlide === slides.length - 1 || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const timer = window.setTimeout(() => setActiveSlide((index) => index + 1), 5000)
    return () => window.clearTimeout(timer)
  }, [activeSlide])

  const slide = slides[activeSlide]

  return (
    <main className="onboarding" aria-label="Giới thiệu SafeNest">
      <header className="onboarding__header">
        <OnboardingLogo />
        <button className="onboarding__skip" type="button" onClick={() => setActiveSlide(slides.length - 1)}>Bỏ qua</button>
      </header>

      <section className="onboarding__slide" aria-live="polite" aria-label={`Giới thiệu ${activeSlide + 1} trên ${slides.length}`}>
        <img className={`onboarding__art ${slide.imageClass}`} src={slide.image} alt="" />
        <h1 className="onboarding__title">{slide.title}</h1>
        <p className="onboarding__description">{slide.description}</p>
      </section>

      <nav className="onboarding__pagination" aria-label="Các trang giới thiệu">
        {slides.map((_, index) => (
          <button
            className={`onboarding__page ${index === activeSlide ? 'onboarding__page--active' : ''}`}
            type="button"
            key={index}
            aria-label={`Trang ${index + 1}`}
            aria-current={index === activeSlide ? 'step' : undefined}
            onClick={() => setActiveSlide(index)}
          />
        ))}
      </nav>

      <button
        className="onboarding__next"
        type="button"
        onClick={() => activeSlide < slides.length - 1 ? setActiveSlide(activeSlide + 1) : setNotice('Màn hình tiếp theo đang được phát triển.')}
      >
        {activeSlide === slides.length - 1 ? 'Bắt đầu ngay' : 'Tiếp theo'}
      </button>
      <p className="onboarding__login">Bạn đã có tài khoản? <button type="button" onClick={() => setNotice('Màn hình đăng nhập đang được phát triển.')}>Đăng nhập</button></p>
      <p className="onboarding__notice" role="status">{notice}</p>
    </main>
  )
}

export default Onboarding
