import { describe, expect, it } from "vitest"
import { nextEntityName, nextRelationshipName, selectionFromIssuePath } from "./ontologyGraph"

describe("ontologyGraph", () => {
  it("picks unique default names", () => {
    expect(nextEntityName([])).toBe("Entity")
    expect(nextEntityName([{ name: "Entity" }])).toBe("Entity2")
    expect(nextRelationshipName([])).toBe("RELATED_TO")
    expect(nextRelationshipName([{ name: "RELATED_TO" }])).toBe("RELATED_TO2")
  })

  it("maps issue paths to inspector selection", () => {
    expect(selectionFromIssuePath("entities[1].name")).toEqual({ kind: "entity", index: 1 })
    expect(selectionFromIssuePath("relationships[0].from")).toEqual({ kind: "relationship", index: 0 })
    expect(selectionFromIssuePath("ontology_version")).toBeNull()
  })
})
