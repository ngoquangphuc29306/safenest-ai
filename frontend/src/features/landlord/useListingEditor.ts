// State and actions of the landlord listing editor (MS-3). All backend decisions live in the pure modules next to this file;
// this hook only wires them to React: URL identity (D8), dirty tracking (D9), generation guard against stale results,
// single-flight Save/Submit (D7) and the photo queue (D6).
import { useCallback, useEffect, useRef, useState } from 'react'
import { createLandlordApi, type ManagedListing } from '../../lib/api/landlordApi'
import { isApiError } from '../../lib/api/client'
import { getAccessToken } from '../../lib/auth/session'
import { EMPTY_FORM, firstInvalidField, formFromVersion, isDirty, validateForm, type FormErrors, type ListingFormValues } from './listingForm'
import { attachmentsMatch, createInFlightGuard, editorMode, latestVersion, saveImages, saveListing, submitListing } from './listingLifecycle'
import { addFiles, attachmentsOf, isBusy, removeItem, retryFailed, runUploads, type QueueItem } from './imageUploads'
import { MEDIA_DISABLED_NOTE, describeLandlordError, isFeatureDisabled, uploadFailure } from './landlordErrors'

const landlordApi = createLandlordApi(getAccessToken)
// The media feature flag is a server setting: once it answered 503 FEATURE_NOT_ENABLED, do not ask again until the page reloads.
let mediaDisabledForSession = false

export type Notice = { tone: 'ok' | 'error'; text: string } | null
export type LoadPhase = 'loading' | 'ready' | 'notfound' | 'error'

interface Options {
  listingId: string | null
  userId: string | null
  /** Development preview: no session and no backend, so nothing is sent. */
  preview: boolean
  onListingIdChange: (id: string | null) => void
}

export function useListingEditor({ listingId, userId, preview, onListingIdChange }: Options) {
  const [phase, setPhase] = useState<LoadPhase>(listingId && !preview ? 'loading' : 'ready')
  const [loadMessage, setLoadMessage] = useState('')
  const [listing, setListingState] = useState<ManagedListing | null>(null)
  const [saved, setSaved] = useState<ListingFormValues>(EMPTY_FORM)
  const [form, setForm] = useState<ListingFormValues>(EMPTY_FORM)
  const [declaration, setDeclaration] = useState(false)
  const [errors, setErrors] = useState<FormErrors>({})
  const [notice, setNotice] = useState<Notice>(null)
  const [busy, setBusy] = useState<'save' | 'submit' | null>(null)
  const [queue, setQueueState] = useState<QueueItem[]>([])
  const [previews, setPreviews] = useState<Record<string, string>>({})
  const [mediaDisabled, setMediaDisabled] = useState(mediaDisabledForSession)
  const [imageMessages, setImageMessages] = useState<string[]>([])
  const [uploading, setUploading] = useState(false)
  const [visibilityBusy, setVisibilityBusy] = useState(false)

  const listingRef = useRef<ManagedListing | null>(null)
  const queueRef = useRef<QueueItem[]>([])
  const urls = useRef(new Map<string, string>())
  const generation = useRef(0)
  const abort = useRef(new AbortController())
  const guard = useRef(createInFlightGuard())
  const writes = useRef<Promise<unknown>>(Promise.resolve())
  const uploadRunning = useRef(false)
  const idCounter = useRef(0)
  const visibilityRunning = useRef(false)

  const setListing = (next: ManagedListing | null) => { listingRef.current = next; setListingState(next) }
  const setQueue = (next: QueueItem[]) => { queueRef.current = next; setQueueState(next) }
  const updateItem = (id: string, patch: Partial<QueueItem>) => setQueue(queueRef.current.map((item) => (item.id === id ? { ...item, ...patch } : item)))

  const revokeAll = () => { urls.current.forEach((url) => URL.revokeObjectURL(url)); urls.current.clear(); setPreviews({}) }
  const setPreview = (id: string, url: string) => { urls.current.set(id, url); setPreviews((current) => ({ ...current, [id]: url })) }
  const dropPreview = (id: string) => {
    const url = urls.current.get(id)
    if (url) URL.revokeObjectURL(url)
    urls.current.delete(id)
    setPreviews((current) => Object.fromEntries(Object.entries(current).filter(([key]) => key !== id)))
  }

  /** Invalidates everything in flight for the previous listing or user. */
  const newGeneration = () => {
    generation.current += 1
    abort.current.abort()
    abort.current = new AbortController()
    uploadRunning.current = false
    setUploading(false)
    visibilityRunning.current = false
    setVisibilityBusy(false)
    return generation.current
  }

  const apply = (next: ManagedListing) => {
    setListing(next)
    const version = latestVersion(next)
    if (version) setSaved(formFromVersion(version))
  }

  async function loadPreviews(id: string, items: QueueItem[], mine: number) {
    for (const item of items) {
      if (!item.mediaId || mediaDisabledForSession) continue
      try {
        const blob = await landlordApi.getMediaBlob(id, item.mediaId, abort.current.signal)
        if (mine !== generation.current) return
        setPreview(item.id, URL.createObjectURL(blob))
      } catch (error) {
        if (mine !== generation.current) return
        if (isFeatureDisabled(error)) { mediaDisabledForSession = true; setMediaDisabled(true); return }
      }
    }
  }

  const load = useCallback(async (id: string) => {
    const mine = newGeneration()
    revokeAll()
    setPhase('loading')
    try {
      const loaded = await landlordApi.getListing(id, abort.current.signal)
      if (mine !== generation.current) return
      apply(loaded)
      const version = latestVersion(loaded)
      setForm(version ? formFromVersion(version) : EMPTY_FORM)
      setDeclaration(false)
      setErrors({})
      setNotice(null)
      const items: QueueItem[] = (version?.images ?? []).filter((image) => image.media_id !== null)
        .sort((a, b) => a.display_order - b.display_order)
        .map((image) => ({ id: `m-${image.media_id}`, name: 'Ảnh phòng', status: 'uploaded', file: null, mediaId: image.media_id, error: null }))
      setQueue(items)
      setPhase('ready')
      void loadPreviews(id, items, mine)
    } catch (error) {
      if (mine !== generation.current) return
      setLoadMessage(describeLandlordError(error))
      setPhase(isApiError(error) && error.status === 404 ? 'notfound' : 'error')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function reset() {
    newGeneration()
    revokeAll()
    setListing(null); setSaved(EMPTY_FORM); setForm(EMPTY_FORM); setDeclaration(false); setErrors({}); setNotice(null); setQueue([]); setImageMessages([]); setPhase('ready')
  }

  useEffect(() => {
    if (preview) return
    if (listingId === null) { if (listingRef.current) reset(); return }
    if (listingRef.current?.id === listingId) return // created or loaded by this editor already
    void load(listingId)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [listingId, preview, load])

  // A different user, or leaving the screen: nothing in flight may report back, and no object URL outlives the screen.
  useEffect(() => () => { newGeneration(); revokeAll() }, [userId])

  const mode = editorMode(listing)
  const version = latestVersion(listing)
  const attachments = attachmentsOf(queue)
  const unsavedImages = mode !== 'new' && !attachmentsMatch(attachments, version)
  const dirty = isDirty(form, saved) || unsavedImages || isBusy(queue) || uploading

  useEffect(() => {
    if (!dirty) return
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  function update<K extends keyof ListingFormValues>(field: K, value: ListingFormValues[K]) {
    setForm((current) => ({ ...current, [field]: value }))
    setErrors((current) => ({ ...current, [field]: undefined }))
    setNotice(null)
  }
  function updateDeclaration(value: boolean) {
    setDeclaration(value)
    setErrors((current) => ({ ...current, declaration: undefined }))
    setNotice(null)
  }

  function showInvalid(next: FormErrors, text: string) {
    setErrors(next)
    setNotice({ tone: 'error', text })
    const first = firstInvalidField(next)
    if (first) window.setTimeout(() => document.querySelector<HTMLElement>('.landlord-create [aria-invalid="true"]')?.focus(), 0)
  }

  function previewNotice() {
    setNotice({ tone: 'error', text: 'Bản xem trước phát triển: không gọi máy chủ nên không lưu hoặc gửi được tin đăng.' })
  }

  /** Save without the single-flight wrapper (the caller owns it). Throws on API failure. */
  async function persist(): Promise<ManagedListing> {
    const mine = generation.current
    const before = listingRef.current
    // The live queue, not the list captured at render time: an upload or a removal may finish while the save is in flight.
    let next = await saveListing(landlordApi, before, form, attachmentsOf(queueRef.current), abort.current.signal)
    if (mine !== generation.current) return next // the editor moved to another listing or user: never apply this result
    const live = attachmentsOf(queueRef.current)
    if (editorMode(before) === 'draft' && !attachmentsMatch(live, latestVersion(next))) next = await saveImages(landlordApi, next, live, abort.current.signal)
    if (mine !== generation.current) return next
    apply(next)
    if (!before) onListingIdChange(next.id)
    return next
  }

  async function saveDraft(): Promise<boolean> {
    if (preview) { previewNotice(); return false }
    if (mode === 'pending') return false
    const found = validateForm(form, 'draft', false)
    if (firstInvalidField(found)) { showInvalid(found, 'Vui lòng kiểm tra các mục được đánh dấu.'); return false }
    setErrors({})
    const mine = generation.current
    const outcome = await guard.current.run(async () => {
      setBusy('save')
      try {
        await persist()
        if (mine !== generation.current) return false // the editor moved on: callers (e.g. adding photos) must not continue on another listing
        setNotice({ tone: 'ok', text: mode === 'reopen' ? 'Đã tạo phiên bản nháp mới.' : 'Đã lưu nháp.' })
        return true
      } catch (error) {
        if (mine === generation.current) setNotice({ tone: 'error', text: describeLandlordError(error) })
        return false
      } finally {
        setBusy(null)
      }
    })
    return outcome.ran && outcome.value
  }

  async function submit(): Promise<void> {
    if (preview) { previewNotice(); return }
    if (mode === 'pending') return
    const found = validateForm(form, 'submit', declaration)
    if (firstInvalidField(found)) { showInvalid(found, 'Vui lòng kiểm tra các mục được đánh dấu.'); return }
    if (isBusy(queue) || uploading) { setNotice({ tone: 'error', text: 'Ảnh đang được tải lên. Vui lòng đợi hoàn tất rồi gửi duyệt.' }); return }
    // A failed or waiting photo would silently be left out of the submitted version.
    if (queueRef.current.some((item) => item.status === 'failed' || item.status === 'pending')) {
      setNotice({ tone: 'error', text: 'Có ảnh chưa tải lên xong. Hãy thử lại hoặc xóa ảnh lỗi trước khi gửi duyệt.' })
      return
    }
    setErrors({})
    const mine = generation.current
    await guard.current.run(async () => {
      setBusy('submit')
      try {
        const before = listingRef.current
        // Images of a draft are attached by their own PATCH; make sure the server has the current set before submitting.
        const live = attachmentsOf(queueRef.current)
        if (editorMode(before) === 'draft' && before && !attachmentsMatch(live, latestVersion(before))) {
          const attached = await saveImages(landlordApi, before, live, abort.current.signal)
          if (mine !== generation.current) return
          apply(attached)
        }
        const result = await submitListing(landlordApi, listingRef.current, form, live, isDirty(form, saved), (savedListing) => {
          if (mine !== generation.current) return
          apply(savedListing)
          if (!before) onListingIdChange(savedListing.id)
        }, abort.current.signal)
        if (mine === generation.current) {
          apply(result)
          setDeclaration(false)
          setNotice({ tone: 'ok', text: 'Đã gửi tin để chờ duyệt. Tin chưa hiển thị công khai cho đến khi được duyệt.' })
        }
      } catch (error) {
        if (mine === generation.current) setNotice({ tone: 'error', text: describeLandlordError(error) })
      } finally {
        setBusy(null)
      }
    })
  }

  /** Show or hide the loaded listing. The server's ManagedListing replaces the state; a failure keeps the old state. */
  async function setVisibility(visible: boolean): Promise<void> {
    const current = listingRef.current
    if (preview || !current || visibilityRunning.current) return
    const mine = generation.current
    visibilityRunning.current = true // a ref, so a second click in the same render sends nothing
    setVisibilityBusy(true)
    try {
      const signal = abort.current.signal
      const result = visible ? await landlordApi.showListing(current.id, signal) : await landlordApi.hideListing(current.id, signal)
      if (mine !== generation.current) return
      setListing(result)
      setNotice(null)
    } catch (error) {
      if (mine === generation.current) setNotice({ tone: 'error', text: describeLandlordError(error) })
    } finally {
      if (mine === generation.current) { visibilityRunning.current = false; setVisibilityBusy(false) }
    }
  }

  function enqueueWrite(job: () => Promise<void>) {
    writes.current = writes.current.then(job, job)
    return writes.current
  }

  async function startUploads(id: string, mine: number) {
    if (uploadRunning.current) return
    uploadRunning.current = true
    setUploading(true)
    try {
      const result = await runUploads({
        get: () => queueRef.current, update: updateItem, describe: uploadFailure, isStale: () => mine !== generation.current,
        upload: async (item) => (await landlordApi.uploadMedia(id, item.file as Blob, abort.current.signal)).file_id,
      })
      if (mine !== generation.current) return
      if (result.featureDisabled) {
        mediaDisabledForSession = true
        setMediaDisabled(true)
        for (const item of queueRef.current.filter((candidate) => candidate.status !== 'uploaded')) dropPreview(item.id)
        setQueue(queueRef.current.filter((item) => item.status === 'uploaded'))
      }
      const current = listingRef.current
      if (result.uploaded > 0 && current && editorMode(current) === 'draft') {
        await enqueueWrite(async () => {
          try {
            const next = await saveImages(landlordApi, listingRef.current as ManagedListing, attachmentsOf(queueRef.current), abort.current.signal)
            if (mine === generation.current) apply(next)
          } catch (error) {
            if (mine === generation.current) setNotice({ tone: 'error', text: `Ảnh đã tải lên nhưng chưa gắn vào tin: ${describeLandlordError(error)}` })
          }
        })
      }
    } finally {
      if (mine === generation.current) { uploadRunning.current = false; setUploading(false) }
    }
  }

  async function addPhotos(selected: File[]) {
    setImageMessages([])
    // Read the bytes now: a picked File can be file-backed (iOS photo library) and the picker is cleared right after the change event.
    const files = await Promise.all(selected.map(async (file) => new File([await file.arrayBuffer()], file.name, { type: file.type })))
    if (preview || mediaDisabled || mode === 'pending' || files.length === 0) return
    // Photos belong to a saved listing: save the draft first (D6).
    let id = listingRef.current?.id ?? null
    if (guard.current.busy) { setNotice({ tone: 'error', text: 'Đang lưu tin. Vui lòng chọn lại ảnh sau khi lưu xong.' }); return }
    if (editorMode(listingRef.current) !== 'draft') {
      const found = validateForm(form, 'draft', false)
      if (firstInvalidField(found)) { showInvalid(found, 'Cần lưu nháp trước khi thêm ảnh. Vui lòng điền các mục được đánh dấu.'); return }
      if (!(await saveDraft())) return
      id = listingRef.current?.id ?? null
    }
    if (!id) return
    const { items, rejected } = addFiles(queueRef.current, files.map((file) => ({ name: file.name, type: file.type, size: file.size, file })), () => `u-${(idCounter.current += 1)}`)
    for (const item of items.slice(queueRef.current.length)) if (item.file) setPreview(item.id, URL.createObjectURL(item.file))
    setImageMessages(rejected)
    setQueue(items)
    void startUploads(id, generation.current)
  }

  function retryUploads() {
    const id = listingRef.current?.id
    if (!id) return
    setImageMessages([])
    setQueue(retryFailed(queueRef.current))
    void startUploads(id, generation.current)
  }

  function removeImage(itemId: string) {
    const item = queueRef.current.find((candidate) => candidate.id === itemId)
    if (!item || item.status === 'uploading') return
    dropPreview(itemId)
    setQueue(removeItem(queueRef.current, itemId))
    const current = listingRef.current
    if (item.status === 'uploaded' && current && editorMode(current) === 'draft') {
      const mine = generation.current
      void enqueueWrite(async () => {
        try {
          const next = await saveImages(landlordApi, listingRef.current as ManagedListing, attachmentsOf(queueRef.current), abort.current.signal)
          if (mine === generation.current) apply(next)
        } catch (error) {
          if (mine === generation.current) setNotice({ tone: 'error', text: describeLandlordError(error) })
        }
      })
    }
  }

  return {
    phase, loadMessage, listing, version, mode, form, saved, declaration, errors, notice, busy, queue, previews, mediaDisabled, imageMessages, uploading, dirty,
    mediaNote: MEDIA_DISABLED_NOTE, uploadsNeedRetry: queue.some((item) => item.status === 'failed' || item.status === 'pending') && !uploading,
    visibilityBusy, setVisibility, visibilityInput: listing ? { ...listing, latest_version_status: version?.status ?? null } : null,
    update, updateDeclaration, saveDraft, submit, addPhotos, retryUploads, removeImage, reload: () => { if (listingId) void load(listingId) },
    startNew: () => { reset(); onListingIdChange(null) },
  }
}
