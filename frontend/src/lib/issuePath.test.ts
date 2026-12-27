import { describe, expect, it } from "vitest"
import { displayIssuePath, fieldId, parseIssuePath } from "./issuePath"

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

  it("shows entity and relationship names instead of indexes", () => {
    const names = {
      entities: [{ name: "Person" }, { name: "Organization" }],
      relationships: [{ name: "WORKS_AT" }],
    }
    expect(displayIssuePath("entities[0].store_label", names)).toBe("entities[Person].store_label")
    expect(displayIssuePath("relationships[0].store_type", names)).toBe("relationships[WORKS_AT].store_type")
    expect(displayIssuePath("entities[0].properties[1].name", names)).toBe("entities[Person].properties[1].name")
    expect(displayIssuePath("entities.Person", names)).toBe("entities.Person")
    expect(displayIssuePath("entities[9].store_label", names)).toBe("entities[9].store_label")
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
