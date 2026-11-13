import type { Size } from './limits.ts'

export type PageProblem = 'unsupported-type' | 'empty-file' | 'decode-failed'
export type PageWarning = { kind: 'low-resolution' }

export interface ContractPage {
  id: string
  file: File
  problem?: PageProblem
  warnings: PageWarning[]
  // Original pixel size after EXIF, from the thumbnail decode.
  sourceSize?: Size
}

export interface NotAddedFile {
  name: string
}

export type StartBlock = 'nothing-selected' | 'page-problem' | 'thumbnails-pending' | 'single-image-too-large' | 'not-acknowledged'

export interface PagesState {
  pages: ContractPage[]
  notAdded: NotAddedFile[]
}

export interface MultiPageControls {
  supported: boolean
  pages: readonly ContractPage[]
  notAdded: readonly NotAddedFile[]
  thumbnails: ReadonlyMap<string, string>
  atCapacity: boolean
  onAddFiles(files: File[]): void
  onRemove(id: string): void
  onMove(id: string, direction: 'up' | 'down'): void
  onDismissNotAdded(): void
  onClear(): void
}

export type PagesAction =
  | { type: 'add'; pages: ContractPage[]; notAdded: NotAddedFile[] }
  | { type: 'patch'; id: string; patch: Partial<Pick<ContractPage, 'problem' | 'warnings' | 'sourceSize'>> }
  | { type: 'remove'; id: string }
  | { type: 'move'; id: string; direction: 'up' | 'down' }
  | { type: 'dismissNotAdded' }
  | { type: 'clear' }
