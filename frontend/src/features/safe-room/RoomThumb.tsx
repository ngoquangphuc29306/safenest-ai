import { useState } from 'react'
import { Image as ImageIcon } from 'lucide-react'
import './safe-room.css'
import { imageNote } from './roomImages'
import { useRoomImages } from './useRoomImages'
import type { PublicRoom } from './types'

/**
 * The first photo of a room, filling its (position: relative, fixed aspect ratio) parent box. Every other state says what it is:
 * no photo, still loading, photos switched off on the server, list not loaded, legacy metadata without a file, file missing.
 */
export default function RoomThumb({ room }: { room: Pick<PublicRoom, 'listing_id' | 'title' | 'images'> }) {
  const result = useRoomImages(room.listing_id, room.images.length)
  const [failedUrl, setFailedUrl] = useState<string | null>(null)
  const first = result?.status === 'ready' ? result.images[0] : undefined
  const note = imageNote(room.images.length, result) ?? (first && failedUrl === first.url ? 'Không tải được ảnh' : null)

  if (note) return <span className="room-thumb__note"><ImageIcon size={20} aria-hidden="true" />{note}</span>
  if (!first) return <span className="room-thumb__skeleton" aria-hidden="true" />
  return (
    <img
      className="room-thumb__img"
      src={first.url}
      alt={first.alt || `Ảnh phòng: ${room.title}`}
      loading="lazy"
      decoding="async"
      referrerPolicy="no-referrer"
      onError={() => setFailedUrl(first.url)}
    />
  )
}
