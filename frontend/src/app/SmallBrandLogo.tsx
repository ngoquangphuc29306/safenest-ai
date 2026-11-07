import '../SmallBrandLogo.css'
import logoShield from '../assets/onboarding-logo-shield.svg'
import logoHouse from '../assets/onboarding-logo-house.svg'

type SmallBrandLogoProps = {
  className?: string
}

function SmallBrandLogo({ className = '' }: SmallBrandLogoProps) {
  return (
    <div className={`small-brand-logo ${className}`} role="img" aria-label="SafeNest">
      <span className="small-brand-logo__word"><span>afe</span><span>est</span></span>
      <img className="small-brand-logo__shield" src={logoShield} width="37" height="42" alt="" />
      <img className="small-brand-logo__house" src={logoHouse} width="36" height="42" alt="" />
    </div>
  )
}

export default SmallBrandLogo
