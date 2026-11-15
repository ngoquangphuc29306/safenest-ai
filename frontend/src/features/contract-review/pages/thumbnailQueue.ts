import type { Size } from './limits.ts'
import type { Rasterizer } from './rasterizer.ts'
import { resourceStats } from './resourceStats.ts'
import type { ContractPage } from './types.ts'

export const THUMBNAIL_OPTIONS = { maxLongEdge: 320, maxPixels: 320 * 320, quality: 0.7 } as const

export interface ThumbnailDone {
  id: string
  url: string
  sourceSize: Size
}

export interface ThumbnailQueueDeps {
  rasterize: Rasterizer['rasterize']
  createObjectURL(blob: Blob): string
  revokeObjectURL(url: string): void
  onDone(result: ThumbnailDone): void
  onFailed(id: string, error: unknown): void
  /** Called whenever `urls` or `pending` changed; never after `dispose`. */
  onChange?(): void
}

export interface ThumbnailQueue {
  /** Live thumbnail URLs by page id; never holds a revoked URL. */
  readonly urls: ReadonlyMap<string, string>
  /** Thumbnails still to make (waiting + the one in flight). */
  readonly pending: number
  enqueue(page: Pick<ContractPage, 'id' | 'file'>): void
  remove(id: string): void
  /** Enqueues every page without a problem that the queue does not know yet; removes ids no longer present. */
  sync(pages: readonly Pick<ContractPage, 'id' | 'file' | 'problem'>[]): void
  /** Aborts all work and revokes every URL. Final: create a new queue to start again (React StrictMode re-runs effects). */
  dispose(): void
}

// One decode at a time keeps peak memory to a single full-size image on phones.
export function createThumbnailQueue(deps: ThumbnailQueueDeps): ThumbnailQueue {
  const urls = new Map<string, string>()
  // Every id this queue has accepted (waiting, running, done or failed), so sync never repeats work.
  const known = new Set<string>()
  const waiting: Pick<ContractPage, 'id' | 'file'>[] = []
  let running: { id: string; controller: AbortController } | undefined
  let disposed = false

  function revoke(id: string): void {
    const url = urls.get(id)
    if (url === undefined) return
    urls.delete(id)
    deps.revokeObjectURL(url)
    resourceStats.liveObjectUrls--
  }

  async function run(page: Pick<ContractPage, 'id' | 'file'>): Promise<void> {
    const controller = new AbortController()
    running = { id: page.id, controller }
    try {
      const { jpeg, sourceSize } = await deps.rasterize(page.file, { ...THUMBNAIL_OPTIONS, signal: controller.signal })
      // A removed page or a disposed queue drops the result before any URL exists.
      if (controller.signal.aborted) return
      const url = deps.createObjectURL(jpeg)
      resourceStats.liveObjectUrls++
      urls.set(page.id, url)
      deps.onDone({ id: page.id, url, sourceSize })
    } catch (error) {
      if (!controller.signal.aborted) deps.onFailed(page.id, error)
    } finally {
      running = undefined
      if (!disposed) {
        deps.onChange?.()
        next()
      }
    }
  }

  function next(): void {
    if (running || disposed) return
    const page = waiting.shift()
    if (page) void run(page)
  }

  function enqueue(page: Pick<ContractPage, 'id' | 'file'>): void {
    if (disposed || known.has(page.id)) return
    known.add(page.id)
    waiting.push(page)
    next()
    deps.onChange?.()
  }

  function remove(id: string): void {
    if (disposed || !known.delete(id)) return
    const index = waiting.findIndex((page) => page.id === id)
    if (index >= 0) waiting.splice(index, 1)
    if (running?.id === id) running.controller.abort()
    revoke(id)
    deps.onChange?.()
  }

  return {
    urls,
    get pending() {
      return waiting.length + (running && !running.controller.signal.aborted ? 1 : 0)
    },
    enqueue,
    remove,
    sync(pages) {
      const present = new Set(pages.map((page) => page.id))
      for (const id of [...known]) if (!present.has(id)) remove(id)
      for (const page of pages) if (!page.problem) enqueue(page)
    },
    dispose() {
      if (disposed) return
      disposed = true
      waiting.length = 0
      running?.controller.abort()
      for (const id of [...urls.keys()]) revoke(id)
      known.clear()
    },
  }
}
