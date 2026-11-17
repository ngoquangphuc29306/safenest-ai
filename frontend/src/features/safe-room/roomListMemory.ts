// The SafeRoom list as it was when a room was opened, so coming back shows the same rooms at the same place. Public data, memory
// only, used once: any other way of reaching the screen loads the first page again.
import type { PublicRoom, RoomFilters, RoomSort } from './types'

/** One list request; its object identity is the key of the request generation. */
export interface RoomQuery { sort: RoomSort; filters: RoomFilters }
export interface SavedList { query: RoomQuery; rooms: PublicRoom[]; hasMore: boolean; nextOffset: number; scrollTop: number }

let savedList: SavedList | null = null

export const savedRoomList = (): SavedList | null => savedList
export function rememberRoomList(list: SavedList | null) { savedList = list }
/** Called when the signed-in user changes (sign-out, expiry, another account): the next person never gets the previous list back. */
export function forgetSavedRoomList() { savedList = null }
