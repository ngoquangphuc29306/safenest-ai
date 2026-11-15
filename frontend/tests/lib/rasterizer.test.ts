import assert from 'node:assert/strict'
import { test } from 'node:test'
import { PageProcessingError } from '../../src/features/contract-review/pages/errors.ts'
import type { Size } from '../../src/features/contract-review/pages/limits.ts'
import { MAX_LONG_EDGE_PX, MAX_PIXELS, JPEG_QUALITY } from '../../src/features/contract-review/pages/limits.ts'
import { resourceStats } from '../../src/features/contract-review/pages/resourceStats.ts'
import { createCanvasRasterizer, isBlankSample } from '../../src/features/contract-review/pages/rasterizer.ts'
import type { RasterCanvas, RasterEnv } from '../../src/features/contract-review/pages/rasterizer.ts'

interface FakeOptions {
  size?: Size
  loadImage?: () => Promise<{ size: Size; source: unknown }>
  createCanvasThrows?: boolean
  drawThrows?: boolean
  blank?: boolean
  toJpeg?: () => Promise<Blob | null>
}

function fakeEnv(opts: FakeOptions = {}) {
  const calls = {
    createObjectURL: 0,
    revokeObjectURL: [] as string[],
    loadImage: 0,
    createCanvas: [] as Size[],
    created: 0,
    release: 0,
    toJpeg: 0,
  }
  const env: RasterEnv = {
    createObjectURL: () => {
      calls.createObjectURL++
      return 'blob:fake'
    },
    revokeObjectURL: (url) => {
      calls.revokeObjectURL.push(url)
    },
    loadImage: () => {
      calls.loadImage++
      return opts.loadImage ? opts.loadImage() : Promise.resolve({ size: opts.size ?? { width: 3000, height: 4000 }, source: {} })
    },
    createCanvas: (size): RasterCanvas => {
      calls.createCanvas.push(size)
      if (opts.createCanvasThrows) throw new Error('out of memory')
      calls.created++
      return {
        draw: () => {
          if (opts.drawThrows) throw new Error('draw failed')
        },
        looksBlank: () => opts.blank ?? false,
        toJpeg: () => {
          calls.toJpeg++
          return opts.toJpeg ? opts.toJpeg() : Promise.resolve(new Blob([new Uint8Array([0xff, 0xd8, 0xff])], { type: 'image/jpeg' }))
        },
        release: () => {
          calls.release++
        },
      }
    },
  }
  return { env, calls }
}

const file = new File([new Uint8Array([1, 2, 3])], 'page.jpg', { type: 'image/jpeg' })
const options = { maxLongEdge: MAX_LONG_EDGE_PX, maxPixels: MAX_PIXELS, quality: JPEG_QUALITY }

function assertCleanedUp(calls: ReturnType<typeof fakeEnv>['calls'], before: typeof resourceStats) {
  assert.equal(calls.release, calls.created)
  assert.equal(calls.revokeObjectURL.length, calls.createObjectURL)
  assert.deepEqual(resourceStats, before)
}

async function expectCode(promise: Promise<unknown>, code: string) {
  await assert.rejects(promise, (error: unknown) => error instanceof PageProcessingError && error.code === code)
}

async function runFailing(opts: FakeOptions, code: string, extra: { encodeTimeoutMs?: number; signal?: AbortSignal } = {}) {
  const before = { ...resourceStats }
  const { env, calls } = fakeEnv(opts)
  const rasterizer = createCanvasRasterizer(env, { encodeTimeoutMs: extra.encodeTimeoutMs })
  await expectCode(rasterizer.rasterize(file, { ...options, signal: extra.signal }), code)
  assertCleanedUp(calls, before)
  return calls
}

test('success: decodes once, fits within limits and returns sizes', async () => {
  const before = { ...resourceStats }
  const { env, calls } = fakeEnv()
  const result = await createCanvasRasterizer(env).rasterize(file, options)
  assert.equal(calls.loadImage, 1)
  assert.deepEqual(calls.createCanvas, [{ width: 1950, height: 2600 }])
  assert.deepEqual(result.size, { width: 1950, height: 2600 })
  assert.deepEqual(result.sourceSize, { width: 3000, height: 4000 })
  assert.equal(result.jpeg.size, 3)
  assert.equal(calls.release, 1)
  assert.deepEqual(calls.revokeObjectURL, ['blob:fake'])
  assert.deepEqual(resourceStats, before)
})

test('loadImage reject -> decode-failed', async () => {
  const calls = await runFailing({ loadImage: () => Promise.reject(new Error('bad')) }, 'decode-failed')
  assert.equal(calls.createCanvas.length, 0)
})

test('0x0 image -> decode-failed', async () => {
  const calls = await runFailing({ size: { width: 0, height: 0 } }, 'decode-failed')
  assert.equal(calls.createCanvas.length, 0)
})

test('createCanvas throws -> canvas-failed', async () => {
  const calls = await runFailing({ createCanvasThrows: true }, 'canvas-failed')
  assert.equal(calls.release, 0)
})

test('draw throws -> canvas-failed, canvas released once', async () => {
  const calls = await runFailing({ drawThrows: true }, 'canvas-failed')
  assert.equal(calls.release, 1)
})

test('blank canvas -> canvas-failed without encoding', async () => {
  const calls = await runFailing({ blank: true }, 'canvas-failed')
  assert.equal(calls.toJpeg, 0)
  assert.equal(calls.release, 1)
})

test('toJpeg null -> encode-failed', async () => {
  const calls = await runFailing({ toJpeg: () => Promise.resolve(null) }, 'encode-failed')
  assert.equal(calls.release, 1)
})

test('toJpeg throws -> encode-failed', async () => {
  const calls = await runFailing({ toJpeg: () => Promise.reject(new Error('encode')) }, 'encode-failed')
  assert.equal(calls.release, 1)
})

test('empty Blob -> encode-failed', async () => {
  const calls = await runFailing({ toJpeg: () => Promise.resolve(new Blob([])) }, 'encode-failed')
  assert.equal(calls.release, 1)
})

test('toJpeg never settles -> encode-failed after timeout, canvas released', async () => {
  const calls = await runFailing({ toJpeg: () => new Promise<Blob | null>(() => {}) }, 'encode-failed', { encodeTimeoutMs: 20 })
  assert.equal(calls.release, 1)
})

test('already aborted -> aborted, no object URL and no decode', async () => {
  const controller = new AbortController()
  controller.abort()
  const calls = await runFailing({}, 'aborted', { signal: controller.signal })
  assert.equal(calls.createObjectURL, 0)
  assert.equal(calls.loadImage, 0)
})

test('abort after decode -> aborted without encoding', async () => {
  const controller = new AbortController()
  const calls = await runFailing(
    {
      loadImage: () => {
        controller.abort()
        return Promise.resolve({ size: { width: 100, height: 100 }, source: {} })
      },
    },
    'aborted',
    { signal: controller.signal },
  )
  assert.equal(calls.toJpeg, 0)
})

test('resourceStats counts the live canvas while toJpeg is pending', async () => {
  const before = { ...resourceStats }
  let resolveJpeg: (blob: Blob) => void = () => {}
  let jpegRequested: () => void = () => {}
  const requested = new Promise<void>((resolve) => {
    jpegRequested = resolve
  })
  const { env } = fakeEnv({
    toJpeg: () => {
      jpegRequested()
      return new Promise<Blob>((resolve) => {
        resolveJpeg = resolve
      })
    },
  })
  const pending = createCanvasRasterizer(env).rasterize(file, options)
  await requested
  assert.equal(resourceStats.liveCanvases, before.liveCanvases + 1)
  assert.equal(resourceStats.liveObjectUrls, before.liveObjectUrls + 1)
  resolveJpeg(new Blob([new Uint8Array([1])]))
  await pending
  assert.deepEqual(resourceStats, before)
})

// 32x32 RGBA samples, as getImageData returns them.
const sample = (fill: number) => new Uint8ClampedArray(32 * 32 * 4).fill(fill)

test('isBlankSample: opaque white (healthy canvas after the white fill) is not blank', () => {
  assert.equal(isBlankSample(sample(255)), false)
})

test('isBlankSample: all-zero (lost or cleared canvas) is blank', () => {
  assert.equal(isBlankSample(sample(0)), true)
})

test('isBlankSample: mostly white page with one dark pixel is not blank', () => {
  const pixels = sample(255)
  pixels.set([0, 0, 0, 255], 4 * 500)
  assert.equal(isBlankSample(pixels), false)
})

test('isBlankSample: uniform opaque black is not blank (something was drawn)', () => {
  const pixels = new Uint8ClampedArray(32 * 32 * 4)
  for (let i = 3; i < pixels.length; i += 4) pixels[i] = 255
  assert.equal(isBlankSample(pixels), false)
})
