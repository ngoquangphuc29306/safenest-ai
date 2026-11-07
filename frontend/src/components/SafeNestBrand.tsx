import safeNestLogo from '../assets/safenest_logo.svg'
import './safe-nest-brand.css'

interface SafeNestBrandProps {
  variant?: 'centered' | 'landlord'
}

export default function SafeNestBrand({ variant = 'centered' }: SafeNestBrandProps) {
  return (
    <div className={`safenest-brand safenest-brand--${variant}`}>
      <img src={safeNestLogo} alt="SafeNest" width="210" height="44" />
    </div>
  )
}
