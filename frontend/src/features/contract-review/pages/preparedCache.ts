export interface PreparedCache {
  get(signature: string): File | undefined
  set(signature: string, file: File): void
  clear(): void
}

// Single slot: only the latest prepared PDF is worth keeping in memory.
export function createPreparedCache(): PreparedCache {
  let slot: { signature: string; file: File } | undefined
  return {
    get: (signature) => (slot?.signature === signature ? slot.file : undefined),
    set: (signature, file) => {
      slot = { signature, file }
    },
    clear: () => {
      slot = undefined
    },
  }
}
