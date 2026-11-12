import { useEffect, useState } from 'react'
import '../Onboarding.css'
import SmallBrandLogo from './SmallBrandLogo'
import safeRoom from '../assets/onboarding-safe-room.svg'
import contract from '../assets/onboarding-contract-original.svg'
import roommatesCircle from '../assets/roommates-circle.svg'
import roommatesAccent from '../assets/roommates-accent.svg'
import roommatesRoof from '../assets/roommates-roof.svg'
import roommatesChimney from '../assets/roommates-chimney.svg'
import roommatesPersonOne from '../assets/roommates-person-one.svg'
import roommatesPersonTwo from '../assets/roommates-person-two.svg'
import roommatesHandshake from '../assets/roommates-handshake.svg'

const slides = [
  {
    image: safeRoom,
    imageClass: 'onboarding__art--safe-room',
    title: <>Khám phá phòng trọ<br />trên SafeNest</>,
    description: <>Khám phá thông tin phòng trọ và các trạng thái xác minh được cung cấp trên SafeNest.</>,
  },
  {
    image: contract,
    imageClass: 'onboarding__art--contract',
    title: <>Hiểu rõ điều khoản<br />trước khi ký</>,
    description: <>Tìm hiểu các điều khoản đặt cọc, thanh toán và những điểm cần lưu ý trước khi ký hợp đồng.</>,
  },
  {
    image: null,
    imageClass: 'onboarding__art--roommates',
    title: <>Kết nối ở ghép,<br />chia sẻ chi phí</>,
    description: <>Tìm bạn cùng phòng văn minh, chia đôi<br />tiền phòng, nhân đôi tiện ích</>,
  },
] as const

function RoommatesIllustration() {
  return (
    <div className="onboarding__art onboarding__art--roommates" aria-hidden="true">
      <img className="roommates__circle" src={roommatesCircle} alt="" />
      <img className="roommates__accent" src={roommatesAccent} alt="" />
      <img className="roommates__roof" src={roommatesRoof} alt="" />
      <img className="roommates__chimney" src={roommatesChimney} alt="" />
      <img className="roommates__person-one" src={roommatesPersonOne} alt="" />
      <img className="roommates__person-two" src={roommatesPersonTwo} alt="" />
      <img className="roommates__handshake" src={roommatesHandshake} alt="" />
      <span className="roommates__emoji">🤝</span>
    </div>
  )
}

type OnboardingProps = {
  initialSlide?: number
  onLogin: (slideIndex: number) => void
  onRegister: (slideIndex: number) => void
}

function Onboarding({ initialSlide = 0, onLogin, onRegister }: OnboardingProps) {
  const [activeSlide, setActiveSlide] = useState(initialSlide)
  // Auto-advance stops for good once the person touches or tabs into the screen (they are reading or choosing).
  const [autoplay, setAutoplay] = useState(true)

  useEffect(() => {
    if (!autoplay || activeSlide === slides.length - 1 || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const timer = window.setTimeout(() => setActiveSlide((index) => index + 1), 5000)
    return () => window.clearTimeout(timer)
  }, [activeSlide, autoplay])

  const slide = slides[activeSlide]

  return (
    <main className="onboarding" aria-label="Giới thiệu SafeNest" onPointerDown={() => setAutoplay(false)} onFocus={() => setAutoplay(false)}>
      <header className="onboarding__header">
        <SmallBrandLogo className="onboarding__logo small-brand-logo--flow" />
        <button className="onboarding__skip" type="button" onClick={() => setActiveSlide(slides.length - 1)}>Bỏ qua</button>
      </header>

      <section className="onboarding__slide" aria-live="polite" aria-label={`Giới thiệu ${activeSlide + 1} trên ${slides.length}`}>
        {slide.image
          ? <img className={`onboarding__art ${slide.imageClass}`} src={slide.image} width="519" height="407" alt="" />
          : <RoommatesIllustration />}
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
        onClick={() => activeSlide < slides.length - 1 ? setActiveSlide(activeSlide + 1) : onRegister(activeSlide)}
      >
        {activeSlide === slides.length - 1 ? 'Bắt đầu ngay' : 'Tiếp theo'}
      </button>
      <p className="onboarding__login">Bạn đã có tài khoản? <button type="button" onClick={() => onLogin(activeSlide)}>Đăng nhập</button></p>
    </main>
  )
}

export default Onboarding
