import type { ComponentType } from 'react'
import { Bath, CarFront, Clock3, CookingPot, Refrigerator, Snowflake, WashingMachine, Wifi } from 'lucide-react'

type AmenityIcon = ComponentType<{ size?: number; 'aria-hidden'?: boolean }>

/** Amenity ids of the preview fixtures with their label and icon. */
export const amenityDisplay: Record<string, { label: string; icon: AmenityIcon }> = {
  wifi: { label: 'Wi-Fi', icon: Wifi },
  'air-conditioner': { label: 'Điều hòa', icon: Snowflake },
  parking: { label: 'Chỗ để xe', icon: CarFront },
  kitchen: { label: 'Bếp', icon: CookingPot },
  bathroom: { label: 'Phòng tắm', icon: Bath },
  'flexible-hours': { label: 'Giờ giấc tự do', icon: Clock3 },
  fridge: { label: 'Tủ lạnh', icon: Refrigerator },
  'washing-machine': { label: 'Máy giặt', icon: WashingMachine },
}

/** The icon for an amenity text stored by the backend, only when the text is exactly a known label; otherwise none. */
export function amenityIconFor(text: string): AmenityIcon | undefined {
  return Object.values(amenityDisplay).find((amenity) => amenity.label === text)?.icon
}
