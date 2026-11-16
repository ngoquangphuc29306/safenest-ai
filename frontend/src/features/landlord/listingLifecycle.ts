// What Save and Submit must call, given the newest version of a listing (D7). Pure orchestration over an injected API.
import type { ImageAttachment, LandlordApi, ManagedListing, ManagedVersion } from '../../lib/api/landlordApi.ts'
import { toDraftBody, toPatchBody, type ListingFormValues } from './listingForm.ts'

/** new: nothing saved yet; draft: the newest version is editable; reopen: it is decided (rejected/approved/withdrawn), so a save starts a new draft; pending: read only. */
export type EditorMode = 'new' | 'draft' | 'reopen' | 'pending'

export function latestVersion(listing: ManagedListing | null): ManagedVersion | null {
  return listing?.versions[0] ?? null
}

export function editorMode(listing: ManagedListing | null): EditorMode {
  const version = latestVersion(listing)
  if (!version) return 'new'
  if (version.status === 'draft') return 'draft'
  return version.status === 'pending_review' ? 'pending' : 'reopen'
}

/** Keeps the alt text a version already stores for a media id (this form has no alt-text field, so it must not erase it). */
export function withAltText(images: ImageAttachment[], version: ManagedVersion | null): ImageAttachment[] {
  const known = new Map((version?.images ?? []).filter((image) => image.media_id !== null).map((image) => [image.media_id, image.alt_text]))
  return images.map((image) => ({ ...image, alt_text: image.alt_text ?? known.get(image.media_id) ?? null }))
}

/** Fields of a version that this form does not edit: a new version must carry them or the backend stores NULL. */
function carriedFields(version: ManagedVersion) {
  const coordinates = version.latitude !== null && version.longitude !== null ? { latitude: version.latitude, longitude: version.longitude } : {}
  return { district: version.district, ward: version.ward, available_from: version.available_from, ...coordinates }
}

type WriteApi = Pick<LandlordApi, 'createListing' | 'patchVersion' | 'createVersion' | 'submitVersion'>

/** Saves the form. Images are only part of a create/new-version body; for a draft they are attached by their own PATCH. */
export async function saveListing(api: WriteApi, listing: ManagedListing | null, form: ListingFormValues, images: ImageAttachment[], signal?: AbortSignal): Promise<ManagedListing> {
  const mode = editorMode(listing)
  const version = latestVersion(listing)
  if (mode === 'new') return api.createListing(toDraftBody(form, images), signal)
  if (listing && version && mode === 'draft') return api.patchVersion(listing.id, version.id, toPatchBody(form), signal)
  if (listing && version && mode === 'reopen') return api.createVersion(listing.id, { ...toDraftBody(form, withAltText(images, version), version.costs, version.availability), ...carriedFields(version) }, signal)
  throw new Error('A version waiting for review cannot be edited')
}

/** Replaces the attached images of the newest DRAFT version (the full array, in display order). */
export async function saveImages(api: WriteApi, listing: ManagedListing, images: ImageAttachment[], signal?: AbortSignal): Promise<ManagedListing> {
  const version = latestVersion(listing)
  if (!version || version.status !== 'draft') throw new Error('Images can only be attached to a draft version')
  return api.patchVersion(listing.id, version.id, { images: withAltText(images, version) }, signal)
}

/**
 * Submits for review: saves first when there is nothing editable or the form changed, then submits the draft it just got.
 * `onSaved` receives the intermediate listing so a failed submit never loses the saved ids.
 */
export async function submitListing(
  api: WriteApi, listing: ManagedListing | null, form: ListingFormValues, images: ImageAttachment[], dirty: boolean,
  onSaved: (saved: ManagedListing) => void, signal?: AbortSignal,
): Promise<ManagedListing> {
  let current = listing
  if (editorMode(current) === 'pending') throw new Error('Already waiting for review')
  if (editorMode(current) !== 'draft' || dirty) {
    current = await saveListing(api, current, form, images, signal)
    onSaved(current)
  }
  const version = latestVersion(current)
  if (!current || !version || version.status !== 'draft') throw new Error('No draft version to submit')
  return api.submitVersion(current.id, version.id, signal)
}

export function attachmentsMatch(attachments: ImageAttachment[], version: ManagedVersion | null): boolean {
  const saved = (version?.images ?? []).filter((image) => image.media_id !== null).sort((a, b) => a.display_order - b.display_order).map((image) => image.media_id)
  return attachments.length === saved.length && attachments.every((attachment, index) => attachment.media_id === saved[index])
}

/** Single-flight: a second call while one is running is ignored (double tap on Save/Submit). */
export function createInFlightGuard() {
  let busy = false
  return {
    get busy() { return busy },
    async run<T>(job: () => Promise<T>): Promise<{ ran: false } | { ran: true; value: T }> {
      if (busy) return { ran: false }
      busy = true
      try {
        return { ran: true, value: await job() }
      } finally {
        busy = false
      }
    },
  }
}
