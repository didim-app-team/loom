import { describe, expect, it } from "vitest"
import { ontologyBodyChanged, ontologySchema, type Ontology } from "./ontology"

const person: Ontology = {
  ontology_version: "0.2.0",
  entities: [
    {
      name: "Person",
      id_keys: ["ext_id"],
      properties: [
        { name: "ext_id", type: "string" as const, required: true },
        { name: "name", type: "string" as const, required: false },
      ],
    },
  ],
  relationships: [],
}

describe("ontologySchema", () => {
  it("accepts the pilot entity", () => {
    expect(ontologySchema.parse(person).entities[0].name).toBe("Person")
  })

  it("rejects optional id_keys", () => {
    const bad = structuredClone(person)
    bad.entities[0].properties[0].required = false
    expect(ontologySchema.safeParse(bad).success).toBe(false)
  })

  it("detects body changes without version", () => {
    const next = structuredClone(person)
    next.ontology_version = "0.2.1"
    next.entities[0].properties.push({ name: "age", type: "int", required: false })
    expect(ontologyBodyChanged(person, next)).toBe(true)
    expect(ontologyBodyChanged(person, { ...person, ontology_version: "0.2.1" })).toBe(false)
  })
})
