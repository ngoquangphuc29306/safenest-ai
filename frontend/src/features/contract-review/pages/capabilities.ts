export interface BrowserFeatures {
  fileApi: boolean
  objectUrl: boolean
  canvas: boolean
  toBlob: boolean
  /** `Blob.prototype.arrayBuffer`, needed to embed JPEGs into the PDF. */
  blobArrayBuffer: boolean
}

interface FeatureScope {
  File?: unknown
  URL?: { createObjectURL?: unknown }
  document?: { createElement(tag: string): { getContext?: unknown } }
  HTMLCanvasElement?: { prototype: { toBlob?: unknown } }
  Blob?: { prototype: { arrayBuffer?: unknown } }
}

function hasCanvas(scope: FeatureScope): boolean {
  try {
    return typeof scope.document?.createElement('canvas').getContext === 'function'
  } catch {
    return false
  }
}

export function detectBrowserFeatures(scope: FeatureScope = globalThis as FeatureScope): BrowserFeatures {
  return {
    fileApi: typeof scope.File === 'function',
    objectUrl: typeof scope.URL?.createObjectURL === 'function',
    canvas: hasCanvas(scope),
    toBlob: typeof scope.HTMLCanvasElement?.prototype?.toBlob === 'function',
    blobArrayBuffer: typeof scope.Blob?.prototype?.arrayBuffer === 'function',
  }
}

export function isMultiPageSupported(features: BrowserFeatures): boolean {
  return features.fileApi && features.objectUrl && features.canvas && features.toBlob && features.blobArrayBuffer
}
