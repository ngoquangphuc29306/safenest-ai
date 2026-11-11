// Report navigation between a finding and its row in the coverage list (Task 7A). DOM only; no data is changed.
import { coverageDomId } from './reportPresentation.ts'
import { findingDomId } from './reportText.ts'

/** Scrolls to a finding and moves keyboard focus to it (the finding announces its title). */
export function focusFinding(findingId: string) {
  const target = document.getElementById(findingDomId(findingId))
  if (!target) return
  target.scrollIntoView({ block: 'start' })
  target.focus({ preventScroll: true })
}

/** The way back from a finding: opens that clause's row in the coverage list and focuses its summary. */
export function focusCoverageEntry(clauseId: string) {
  const row = document.getElementById(coverageDomId(clauseId))
  if (!(row instanceof HTMLDetailsElement)) return
  row.open = true
  row.scrollIntoView({ block: 'start' })
  row.querySelector('summary')?.focus({ preventScroll: true })
}
