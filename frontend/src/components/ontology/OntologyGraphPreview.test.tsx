import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"
import { OntologyGraphPreview } from "./OntologyGraphPreview"
import { personOntology } from "@/test/db"

describe("OntologyGraphPreview", () => {
  it("renders empty, isolated, and self-referential graphs", () => {
    const { rerender } = render(
      <OntologyGraphPreview ontology={{ ontology_version: "0.1.0", entities: [], relationships: [] }} />,
    )
    expect(screen.getByText("표시할 엔티티가 없습니다")).toBeInTheDocument()

    rerender(
      <OntologyGraphPreview
        ontology={{
          ontology_version: "0.1.0",
          entities: [{ name: "Person", id_keys: ["ext_id"], properties: [{ name: "ext_id", type: "string", required: true }] }],
          relationships: [],
        }}
      />,
    )
    expect(screen.getByRole("button", { name: "Person" })).toBeInTheDocument()

    const self = personOntology()
    self.relationships = [{ name: "KNOWS", from: "Person", to: "Person", properties: [] }]
    rerender(<OntologyGraphPreview ontology={self} />)
    expect(screen.getByRole("button", { name: "KNOWS" })).toBeInTheDocument()
  })
})
