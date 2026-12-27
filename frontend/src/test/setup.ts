import "@testing-library/jest-dom/vitest"
import { afterAll, afterEach, beforeAll } from "vitest"
import { useWorkspace } from "@/stores/workspace"
import { resetDb } from "./db"
import { server } from "./handlers"

class ResizeObserverMock {
  callback: ResizeObserverCallback
  constructor(callback: ResizeObserverCallback) {
    this.callback = callback
  }
  observe(target: Element) {
    setTimeout(() => {
      const width = target instanceof HTMLElement ? target.offsetWidth : 800
      const height = target instanceof HTMLElement ? target.offsetHeight : 600
      this.callback(
        [
          {
            target,
            contentRect: { width, height, top: 0, left: 0, bottom: height, right: width, x: 0, y: 0, toJSON: () => ({}) },
          } as ResizeObserverEntry,
        ],
        this as unknown as ResizeObserver,
      )
    }, 0)
  }
  unobserve() {}
  disconnect() {}
}

class DOMMatrixReadOnlyMock {
  m22: number
  constructor(transform?: string) {
    const scale = transform?.match(/scale\(([1-9.])\)/)?.[1]
    this.m22 = scale !== undefined ? Number(scale) : 1
  }
}

globalThis.ResizeObserver = ResizeObserverMock as unknown as typeof ResizeObserver
;(globalThis as unknown as { DOMMatrixReadOnly: typeof DOMMatrixReadOnlyMock }).DOMMatrixReadOnly = DOMMatrixReadOnlyMock

Object.defineProperties(HTMLElement.prototype, {
  offsetHeight: {
    configurable: true,
    get() {
      return parseFloat((this as HTMLElement).style.height) || 600
    },
  },
  offsetWidth: {
    configurable: true,
    get() {
      return parseFloat((this as HTMLElement).style.width) || 800
    },
  },
})

HTMLElement.prototype.getBoundingClientRect = function getBoundingClientRect() {
  const width = this.offsetWidth
  const height = this.offsetHeight
  return { x: 0, y: 0, top: 0, left: 0, bottom: height, right: width, width, height, toJSON: () => ({}) }
}

;(SVGElement.prototype as unknown as { getBBox: () => DOMRect }).getBBox = () =>
  ({ x: 0, y: 0, width: 0, height: 0 }) as DOMRect

Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => false,
  }),
})

beforeAll(() => server.listen({ onUnhandledFrame: "error" }))
afterEach(() => {
  server.resetHandlers()
  resetDb()
  useWorkspace.setState({ sidebarOpen: true, ontologyDirty: false, mappingDirty: false })
})
afterAll(() => server.close())
