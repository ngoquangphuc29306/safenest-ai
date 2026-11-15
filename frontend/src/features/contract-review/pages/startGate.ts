import { canSendOriginalImage } from './limits.ts'
import type { ContractPage, StartBlock } from './types.ts'

export interface StartGateInput {
  mode: 'file' | 'pages'
  hasFile: boolean
  pages: readonly ContractPage[]
  pending: number
  acknowledged: boolean
}

/** Whether the real flow may start; checks run in a fixed order so the first blocking reason is the one shown. */
export function startGate({ mode, hasFile, pages, pending, acknowledged }: StartGateInput): { allowed: true } | { allowed: false; reason: StartBlock } {
  const block = (reason: StartBlock) => ({ allowed: false as const, reason })
  if (mode === 'file') {
    // The legacy single file keeps validateFile as its only size check (no pixel check here).
    if (!hasFile) return block('nothing-selected')
  } else {
    if (pages.length === 0) return block('nothing-selected')
    if (pages.some((page) => page.problem)) return block('page-problem')
    if (pending > 0) return block('thumbnails-pending')
    // One page is uploaded as the original image, never converted: it must fit the backend's image limits.
    const [only] = pages
    if (pages.length === 1 && (!only.sourceSize || !canSendOriginalImage(only.file, only.sourceSize))) return block('single-image-too-large')
  }
  return acknowledged ? { allowed: true } : block('not-acknowledged')
}
