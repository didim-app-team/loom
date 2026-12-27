import { describe, expect, it } from "vitest"
import { missingIdKeys } from "./mapping"

describe("mapping id_keys", () => {
  it("requires domain id_keys in property_map", () => {
    expect(missingIdKeys(["ext_id"], { name: "name" })).toEqual(["ext_id"])
    expect(missingIdKeys(["ext_id"], { ext_id: "ext_id" })).toEqual([])
  })
})
