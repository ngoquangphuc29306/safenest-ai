interface AccountOutlineIconProps {
  className: string
}

/** Shared thin-outline account icon used by landlord and renter navigation. */
export default function AccountOutlineIcon({ className }: AccountOutlineIconProps) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="7.5" r="4" />
      <path d="M4 21a8 8 0 0 1 16 0" />
    </svg>
  )
}
