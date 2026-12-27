import { describe, expect, it } from "vitest"
import { bumpSemver } from "./semver"

describe("semver", () => {
  it("bumps patch minor and major", () => {
    expect(bumpSemver("0.2.0", "patch")).toBe("0.2.1")
    expect(bumpSemver("0.2.3", "minor")).toBe("0.3.0")
    expect(bumpSemver("1.4.9", "major")).toBe("2.0.0")
  })

  it("falls back for nonstandard versions", () => {
    expect(bumpSemver("draft", "patch")).toBe("draft.1")
    expect(bumpSemver("1.2", "minor")).toBe("1.2.1")
  })
})
