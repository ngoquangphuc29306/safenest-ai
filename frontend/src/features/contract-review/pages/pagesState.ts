import { isSupportedImage, MAX_PAGES } from './limits.ts'
import type { ContractPage, NotAddedFile, PagesAction, PagesState } from './types.ts'

export const emptyPages: PagesState = { pages: [], notAdded: [] }

export function isAtCapacity(state: PagesState): boolean {
  return state.pages.length >= MAX_PAGES
}

export function pagesSignature(pages: readonly ContractPage[]): string {
  return pages.map((p) => p.id).join('|')
}

// Files are never deduplicated: two photos with identical metadata may be different pages.
export function planAddition(
  existing: number,
  files: readonly File[],
  newId: () => string,
): { pages: ContractPage[]; notAdded: NotAddedFile[] } {
  const room = Math.max(0, MAX_PAGES - existing)
  const pages = files.slice(0, room).map((file): ContractPage => {
    const problem = file.size === 0 ? 'empty-file' : isSupportedImage(file) ? undefined : 'unsupported-type'
    return problem ? { id: newId(), file, problem, warnings: [] } : { id: newId(), file, warnings: [] }
  })
  return { pages, notAdded: files.slice(room).map((f) => ({ name: f.name })) }
}

export function pagesReducer(state: PagesState, action: PagesAction): PagesState {
  switch (action.type) {
    case 'add': {
      const room = Math.max(0, MAX_PAGES - state.pages.length)
      return {
        pages: [...state.pages, ...action.pages.slice(0, room)],
        notAdded: [...state.notAdded, ...action.notAdded, ...action.pages.slice(room).map((p) => ({ name: p.file.name }))],
      }
    }
    case 'patch':
      return { ...state, pages: state.pages.map((p) => (p.id === action.id ? { ...p, ...action.patch } : p)) }
    case 'remove':
      return { ...state, pages: state.pages.filter((p) => p.id !== action.id) }
    case 'move': {
      const from = state.pages.findIndex((p) => p.id === action.id)
      const to = from + (action.direction === 'up' ? -1 : 1)
      if (from < 0 || to < 0 || to >= state.pages.length) return state
      const pages = [...state.pages]
      ;[pages[from], pages[to]] = [pages[to], pages[from]]
      return { ...state, pages }
    }
    case 'dismissNotAdded':
      return { ...state, notAdded: [] }
    case 'clear':
      return { pages: [], notAdded: [] }
  }
}
