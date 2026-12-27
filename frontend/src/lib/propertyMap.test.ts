import { describe, expect, it } from "vitest"
import { sanitizePropertyMap } from "./propertyMap"

describe("sanitizePropertyMap", () => {
  it("drops empty and blank values", () => {
    expect(sanitizePropertyMap({ ext_id: "ext_id", name: "", age: "  " })).toEqual({
      ext_id: "ext_id",
    })
  })
})
