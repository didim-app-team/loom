import { describe, expect, it } from "vitest"
import { fieldId, parseIssuePath } from "./issuePath"

describe("issuePath", () => {
  it("parses nested entity property paths", () => {
    expect(parseIssuePath("entities[0].properties[1].name")).toEqual([
      "entities",
      "0",
      "properties",
      "1",
      "name",
    ])
    expect(fieldId("entities[0].properties[1].name")).toBe("field-entities-0-properties-1-name")
  })

  it("parses mapping property_map paths", () => {
    expect(parseIssuePath("entities[0].property_map.ext_id")).toEqual([
      "entities",
      "0",
      "property_map",
      "ext_id",
    ])
  })

  it("parses relationship and store pin paths", () => {
    expect(parseIssuePath("relationships[2].from")).toEqual(["relationships", "2", "from"])
    expect(parseIssuePath("stores.store_a.ontology_version")).toEqual([
      "stores",
      "store_a",
      "ontology_version",
    ])
  })
})
