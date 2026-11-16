// Upload queue for listing photos (D6): one at a time, per-image state, retry sends only failed files, stale results are dropped.
import type { ImageAttachment } from '../../lib/api/landlordApi.ts'

export const MAX_IMAGES = 10
export const MAX_IMAGE_BYTES = 5 * 1024 * 1024
const ALLOWED_TYPES = ['image/jpeg', 'image/png']

export type UploadStatus = 'pending' | 'uploading' | 'uploaded' | 'failed'
export interface QueueItem {
  id: string
  name: string
  status: UploadStatus
  /** Present until uploaded; a persisted image (loaded from the server) has none. */
  file: Blob | null
  mediaId: string | null
  error: string | null
}

export interface FileInfo { name: string; type: string; size: number }

export function checkFile(file: FileInfo): string | null {
  if (!ALLOWED_TYPES.includes(file.type)) return `${file.name}: chỉ nhận ảnh JPEG hoặc PNG.`
  if (file.size > MAX_IMAGE_BYTES) return `${file.name}: ảnh vượt quá 5 MB.`
  if (file.size === 0) return `${file.name}: tệp ảnh trống.`
  return null
}

/** Adds the acceptable files as `pending`; the rest come back as messages. The cap counts every image of the listing. */
export function addFiles(items: QueueItem[], files: Array<FileInfo & { file: Blob }>, newId: () => string): { items: QueueItem[]; rejected: string[] } {
  const rejected: string[] = []
  const next = [...items]
  for (const file of files) {
    const problem = checkFile(file)
    if (problem) { rejected.push(problem); continue }
    if (next.length >= MAX_IMAGES) { rejected.push(`Mỗi tin đăng tối đa ${MAX_IMAGES} ảnh.`); break }
    next.push({ id: newId(), name: file.name, status: 'pending', file: file.file, mediaId: null, error: null })
  }
  return { items: next, rejected }
}

/** Failed images become pending again; uploaded ones are never touched, so a retry cannot upload them twice. */
export function retryFailed(items: QueueItem[]): QueueItem[] {
  return items.map((item) => (item.status === 'failed' ? { ...item, status: 'pending', error: null } : item))
}

export function removeItem(items: QueueItem[], id: string): QueueItem[] {
  return items.filter((item) => item.id !== id)
}

/** The images to attach, in display order, from what is already uploaded. */
export function attachmentsOf(items: QueueItem[]): ImageAttachment[] {
  return items.filter((item) => item.status === 'uploaded' && item.mediaId).map((item, index) => ({ media_id: item.mediaId as string, display_order: index, alt_text: null }))
}

export function isBusy(items: QueueItem[]): boolean {
  return items.some((item) => item.status === 'uploading')
}

export interface RunOptions {
  get: () => QueueItem[]
  update: (id: string, patch: Partial<QueueItem>) => void
  upload: (item: QueueItem) => Promise<string>
  describe: (error: unknown) => { message: string; stop: boolean; featureDisabled: boolean }
  /** True once the listing or the user changed: nothing more is uploaded and nothing more is reported. */
  isStale: () => boolean
}

/** Uploads pending items one after another. Returns how many uploaded and whether it stopped early or the feature is off. */
export async function runUploads(options: RunOptions): Promise<{ uploaded: number; featureDisabled: boolean; stopped: boolean }> {
  let uploaded = 0
  for (;;) {
    if (options.isStale()) return { uploaded, featureDisabled: false, stopped: true }
    const item = options.get().find((candidate) => candidate.status === 'pending')
    if (!item) return { uploaded, featureDisabled: false, stopped: false }
    options.update(item.id, { status: 'uploading', error: null })
    try {
      const mediaId = await options.upload(item)
      if (options.isStale()) return { uploaded, featureDisabled: false, stopped: true }
      options.update(item.id, { status: 'uploaded', mediaId, file: null })
      uploaded += 1
    } catch (error) {
      if (options.isStale()) return { uploaded, featureDisabled: false, stopped: true }
      const failure = options.describe(error)
      options.update(item.id, { status: 'failed', error: failure.message })
      if (failure.stop) return { uploaded, featureDisabled: failure.featureDisabled, stopped: true }
    }
  }
}
