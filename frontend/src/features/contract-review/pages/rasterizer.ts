import { PageProcessingError } from './errors.ts'
import { fitWithin } from './limits.ts'
import type { Size } from './limits.ts'
import { resourceStats } from './resourceStats.ts'

export interface RasterCanvas {
  /** Fills white, then draws `source` scaled to `size`; throws if allocation or drawing fails. */
  draw(source: unknown, size: Size): void
  /**
   * True when a ~32x32 downscale of the canvas is fully transparent (every RGBA channel 0).
   * `draw` fills opaque white first, so only a lost/cleared canvas reads back as all zero.
   */
  looksBlank(): boolean
  toJpeg(quality: number): Promise<Blob | null>
  release(): void
}

export interface RasterEnv {
  createObjectURL(blob: Blob): string
  revokeObjectURL(url: string): void
  loadImage(url: string): Promise<{ size: Size; source: unknown }>
  createCanvas(size: Size): RasterCanvas
}

export interface RasterResult {
  jpeg: Blob
  size: Size
  sourceSize: Size
}

export interface Rasterizer {
  rasterize(
    file: File,
    options: { maxLongEdge: number; maxPixels: number; quality: number; signal?: AbortSignal },
  ): Promise<RasterResult>
}

const BLANK_SAMPLE_PX = 32

/** RGBA bytes (getImageData order) with every channel 0: the canvas never received the white fill. */
export function isBlankSample(rgba: Uint8ClampedArray): boolean {
  return rgba.every((channel) => channel === 0)
}

function throwIfAborted(signal?: AbortSignal): void {
  if (signal?.aborted) throw new PageProcessingError('aborted')
}

async function encode(canvas: RasterCanvas, quality: number, timeoutMs: number): Promise<Blob> {
  let timer: ReturnType<typeof setTimeout> | undefined
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error('JPEG encode timed out')), timeoutMs)
  })
  let blob: Blob | null
  try {
    blob = await Promise.race([canvas.toJpeg(quality), timeout])
  } catch (cause) {
    throw new PageProcessingError('encode-failed', { cause })
  } finally {
    clearTimeout(timer)
  }
  if (!blob || blob.size === 0) throw new PageProcessingError('encode-failed')
  return blob
}

export function createCanvasRasterizer(
  env: RasterEnv = createBrowserEnv(),
  { encodeTimeoutMs = 30_000 }: { encodeTimeoutMs?: number } = {},
): Rasterizer {
  return {
    async rasterize(file, { maxLongEdge, maxPixels, quality, signal }) {
      throwIfAborted(signal)
      const url = env.createObjectURL(file)
      resourceStats.liveObjectUrls++
      let canvas: RasterCanvas | undefined
      try {
        let image: { size: Size; source: unknown }
        let size: Size
        try {
          image = await env.loadImage(url)
          // fitWithin rejects 0x0 / non-finite sizes, which mean the browser could not decode the image.
          size = fitWithin(image.size, { maxLongEdge, maxPixels })
        } catch (cause) {
          throw new PageProcessingError('decode-failed', { cause })
        }
        throwIfAborted(signal)

        let blank: boolean
        try {
          canvas = env.createCanvas(size)
          resourceStats.liveCanvases++
          canvas.draw(image.source, size)
          blank = canvas.looksBlank()
        } catch (cause) {
          throw new PageProcessingError('canvas-failed', { cause })
        }
        if (blank) throw new PageProcessingError('canvas-failed')
        throwIfAborted(signal)

        const jpeg = await encode(canvas, quality, encodeTimeoutMs)
        return { jpeg, size, sourceSize: { ...image.size } }
      } finally {
        try {
          if (canvas) {
            canvas.release()
            resourceStats.liveCanvases--
          }
        } finally {
          env.revokeObjectURL(url)
          resourceStats.liveObjectUrls--
        }
      }
    },
  }
}

function context2d(canvas: HTMLCanvasElement): CanvasRenderingContext2D {
  const context = canvas.getContext('2d')
  if (!context) throw new Error('Canvas 2D context unavailable')
  return context
}

function freeCanvas(canvas: HTMLCanvasElement): void {
  canvas.width = 0
  canvas.height = 0
}

function createBrowserCanvas({ width, height }: Size): RasterCanvas {
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  let context: CanvasRenderingContext2D
  try {
    context = context2d(canvas)
  } catch (error) {
    freeCanvas(canvas)
    throw error
  }
  return {
    draw(source, size) {
      context.fillStyle = '#fff'
      context.fillRect(0, 0, size.width, size.height)
      // Drawing an <img> applies EXIF orientation (Phase 0 spike: Chromium, WebKit, iPhone).
      context.drawImage(source as CanvasImageSource, 0, 0, size.width, size.height)
    },
    looksBlank() {
      const sample = document.createElement('canvas')
      sample.width = BLANK_SAMPLE_PX
      sample.height = BLANK_SAMPLE_PX
      try {
        const sampleContext = context2d(sample)
        sampleContext.drawImage(canvas, 0, 0, BLANK_SAMPLE_PX, BLANK_SAMPLE_PX)
        return isBlankSample(sampleContext.getImageData(0, 0, BLANK_SAMPLE_PX, BLANK_SAMPLE_PX).data)
      } finally {
        freeCanvas(sample)
      }
    },
    toJpeg(quality) {
      return new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality))
    },
    release() {
      freeCanvas(canvas)
    },
  }
}

/** Real <img> + <canvas> environment. Touches the DOM only when its methods are called. */
export function createBrowserEnv(): RasterEnv {
  return {
    createObjectURL: (blob) => URL.createObjectURL(blob),
    revokeObjectURL: (url) => URL.revokeObjectURL(url),
    loadImage: (url) =>
      new Promise((resolve, reject) => {
        const image = new Image()
        image.onload = () => resolve({ size: { width: image.naturalWidth, height: image.naturalHeight }, source: image })
        image.onerror = () => reject(new Error('Image decode failed'))
        image.src = url
      }),
    createCanvas: createBrowserCanvas,
  }
}
