import assert from 'node:assert/strict'
import { test } from 'node:test'
import { detectBrowserFeatures, isMultiPageSupported } from '../../src/features/contract-review/pages/capabilities.ts'

const fn = () => {}

function fullScope() {
  return {
    File: fn,
    URL: { createObjectURL: fn },
    document: { createElement: () => ({ getContext: fn }) },
    HTMLCanvasElement: { prototype: { toBlob: fn as unknown } },
    Blob: { prototype: { arrayBuffer: fn as unknown } },
  }
}

test('full scope is supported', () => {
  const features = detectBrowserFeatures(fullScope())
  assert.deepEqual(features, { fileApi: true, objectUrl: true, canvas: true, toBlob: true, blobArrayBuffer: true })
  assert.equal(isMultiPageSupported(features), true)
})

test('missing File -> unsupported', () => {
  const scope = { ...fullScope(), File: undefined }
  assert.equal(isMultiPageSupported(detectBrowserFeatures(scope)), false)
})

test('missing URL.createObjectURL -> unsupported', () => {
  const scope = { ...fullScope(), URL: {} }
  assert.equal(isMultiPageSupported(detectBrowserFeatures(scope)), false)
})

test('missing HTMLCanvasElement.prototype.toBlob -> unsupported', () => {
  const scope = { ...fullScope(), HTMLCanvasElement: { prototype: {} } }
  assert.equal(isMultiPageSupported(detectBrowserFeatures(scope)), false)
})

test('missing Blob.prototype.arrayBuffer -> unsupported', () => {
  const scope = { ...fullScope(), Blob: { prototype: {} } }
  assert.equal(isMultiPageSupported(detectBrowserFeatures(scope)), false)
})

test('canvas without getContext -> unsupported', () => {
  const scope = { ...fullScope(), document: { createElement: () => ({}) } }
  const features = detectBrowserFeatures(scope)
  assert.equal(features.canvas, false)
  assert.equal(isMultiPageSupported(features), false)
})

test('createElement that throws does not throw out', () => {
  const scope = {
    ...fullScope(),
    document: {
      createElement: (): { getContext?: unknown } => {
        throw new Error('no DOM')
      },
    },
  }
  assert.equal(detectBrowserFeatures(scope).canvas, false)
})

test('empty scope does not throw and reports nothing', () => {
  assert.deepEqual(detectBrowserFeatures({}), {
    fileApi: false,
    objectUrl: false,
    canvas: false,
    toBlob: false,
    blobArrayBuffer: false,
  })
})

test('default scope (Node globalThis) does not throw and is unsupported', () => {
  assert.equal(isMultiPageSupported(detectBrowserFeatures()), false)
})
