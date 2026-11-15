export interface PreparationRun {
  readonly signature: string
  readonly signal: AbortSignal
  /** True at most once, and only while the run has not been cancelled. */
  claim(): boolean
  /** Call in `finally` once the run's async work has really stopped. */
  end(): void
}

export interface PreparationGuard {
  /** Null while a previous run has not called `end()`, even if it was cancelled. */
  begin(signature: string): PreparationRun | null
  /** Aborts the current run; idempotent; no-op without a run; never blocks later `begin`. */
  cancel(): void
  readonly busy: boolean
}

export function createPreparationGuard(): PreparationGuard {
  let current: { run: PreparationRun; controller: AbortController } | null = null

  return {
    begin(signature) {
      if (current) return null
      const controller = new AbortController()
      let claimed = false
      const run: PreparationRun = {
        signature,
        signal: controller.signal,
        claim() {
          if (claimed || controller.signal.aborted) return false
          claimed = true
          return true
        },
        end() {
          // A stale run must not release a newer one.
          if (current?.run === run) current = null
        },
      }
      current = { run, controller }
      return run
    },
    cancel() {
      current?.controller.abort()
    },
    get busy() {
      return current !== null
    },
  }
}
