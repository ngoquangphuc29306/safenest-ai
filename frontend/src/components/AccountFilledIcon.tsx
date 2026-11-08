interface AccountFilledIconProps {
  className: string
}

/** Shared selected account icon used by landlord and renter navigation. */
export default function AccountFilledIcon({ className }: AccountFilledIconProps) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <circle cx="12" cy="7" r="4" />
      <path d="M3 22a9 9 0 0 1 18 0z" />
    </svg>
  )
}
