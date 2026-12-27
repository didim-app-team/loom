import "@testing-library/jest-dom/vitest"
import { afterAll, afterEach, beforeAll } from "vitest"
import { useWorkspace } from "@/stores/workspace"
import { resetDb } from "./db"
import { server } from "./handlers"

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
