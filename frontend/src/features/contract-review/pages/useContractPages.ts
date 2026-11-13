import { useEffect, useReducer, useRef, useState } from 'react'
import { detectBrowserFeatures, isMultiPageSupported } from './capabilities.ts'
import { isLowResolution } from './limits.ts'
import { emptyPages, isAtCapacity, pagesReducer, pagesSignature, planAddition } from './pagesState.ts'
import { createPreparedCache } from './preparedCache.ts'
import type { PreparedCache } from './preparedCache.ts'
import { createCanvasRasterizer } from './rasterizer.ts'
import type { Rasterizer } from './rasterizer.ts'
import { createThumbnailQueue } from './thumbnailQueue.ts'
import type { ThumbnailQueue } from './thumbnailQueue.ts'
import type { MultiPageControls, PagesState } from './types.ts'

const NO_THUMBNAILS: ReadonlyMap<string, string> = new Map()

function sameEntries(a: ReadonlyMap<string, string>, b: ReadonlyMap<string, string>): boolean {
  if (a.size !== b.size) return false
  for (const [id, url] of a) if (b.get(id) !== url) return false
  return true
}

/** `deps.rasterizer` must be stable: a new instance restarts every thumbnail. */
export function useContractPages(deps: { rasterizer?: Rasterizer } = {}): {
  controls: MultiPageControls
  state: PagesState
  cache: PreparedCache
  signature: string
  pending: number
} {
  const [state, dispatch] = useReducer(pagesReducer, emptyPages)
  const [thumbnails, setThumbnails] = useState(NO_THUMBNAILS)
  const [supported] = useState(() => isMultiPageSupported(detectBrowserFeatures()))
  const [cache] = useState(createPreparedCache)
  const [defaultRasterizer] = useState(() => createCanvasRasterizer())
  const rasterizer = deps.rasterizer ?? defaultRasterizer
  // crypto.randomUUID is missing on plain-HTTP origins; ids only need to be unique within this hook.
  const lastId = useRef(0)
  const queueRef = useRef<ThumbnailQueue | null>(null)

  // One queue per effect run: StrictMode's mount → cleanup → mount disposes the first (revoking its URLs) and builds anew.
  useEffect(() => {
    const queue = createThumbnailQueue({
      rasterize: (file, options) => rasterizer.rasterize(file, options),
      createObjectURL: (blob) => URL.createObjectURL(blob),
      revokeObjectURL: (url) => URL.revokeObjectURL(url),
      onDone: ({ id, sourceSize }) =>
        dispatch({ type: 'patch', id, patch: { sourceSize, warnings: isLowResolution(sourceSize) ? [{ kind: 'low-resolution' }] : [] } }),
      onFailed: (id) => dispatch({ type: 'patch', id, patch: { problem: 'decode-failed' } }),
      onChange: () => setThumbnails((current) => (sameEntries(current, queue.urls) ? current : new Map(queue.urls))),
    })
    queueRef.current = queue
    return () => {
      queue.dispose()
      queueRef.current = null
      setThumbnails(NO_THUMBNAILS)
    }
  }, [rasterizer])

  // Declared after the queue effect so it runs after it, including when the rasterizer changes.
  useEffect(() => {
    queueRef.current?.sync(state.pages)
  }, [state.pages, rasterizer])

  // Pages still waiting for a thumbnail: derived, so a rebuilt queue is counted from scratch.
  const pending = state.pages.filter((page) => !page.problem && !thumbnails.has(page.id)).length

  const controls: MultiPageControls = {
    supported,
    pages: state.pages,
    notAdded: state.notAdded,
    thumbnails,
    atCapacity: isAtCapacity(state),
    onAddFiles(files) {
      // A cancelled picker or camera gives no files: nothing changes.
      if (files.length === 0) return
      dispatch({ type: 'add', ...planAddition(state.pages.length, files, () => `page-${++lastId.current}`) })
    },
    onRemove: (id) => dispatch({ type: 'remove', id }),
    onMove: (id, direction) => dispatch({ type: 'move', id, direction }),
    onDismissNotAdded: () => dispatch({ type: 'dismissNotAdded' }),
    onClear() {
      cache.clear()
      dispatch({ type: 'clear' })
    },
  }

  return { controls, state, cache, signature: pagesSignature(state.pages), pending }
}
