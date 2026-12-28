import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"
import { OntologyGraphCanvas } from "./OntologyGraphCanvas"
import { personOntology } from "@/test/db"

const noop = () => undefined

describe("OntologyGraphCanvas", () => {
  it("renders empty, isolated, and self-referential graphs", async () => {
    const { rerender } = render(
      <OntologyGraphCanvas
        ontology={{ ontology_version: "0.1.0", entities: [], relationships: [] }}
        onSelectEntity={noop}
        onSelectRelationship={noop}
        onAddEntity={noop}
        onConnect={noop}
      />,
    )
    expect(screen.getByText("표시할 엔티티가 없습니다")).toBeInTheDocument()

    rerender(
      <OntologyGraphCanvas
        ontology={{
          ontology_version: "0.1.0",
          entities: [{ name: "Person", id_keys: ["ext_id"], properties: [{ name: "ext_id", type: "string", required: true }] }],
          relationships: [],
        }}
        onSelectEntity={noop}
        onSelectRelationship={noop}
        onAddEntity={noop}
        onConnect={noop}
      />,
    )
    expect(await screen.findByRole("button", { name: "Person" })).toBeInTheDocument()
    expect(screen.getByRole("application", { name: "온톨로지 그래프" })).toBeInTheDocument()

    const self = personOntology()
    self.relationships = [{ name: "KNOWS", from: "Person", to: "Person", properties: [] }]
    rerender(
      <OntologyGraphCanvas
        ontology={self}
        onSelectEntity={noop}
        onSelectRelationship={noop}
        onAddEntity={noop}
        onConnect={noop}
      />,
    )
    expect(await screen.findByRole("button", { name: "KNOWS" })).toBeInTheDocument()
    expect(document.querySelector(".react-flow__edge-path")?.getAttribute("marker-end")).toMatch(/^url\(/)
  })

  it("keeps default graph labels at the surrounding text-sm size", async () => {
    const ontology = personOntology()
    ontology.relationships = [{ name: "KNOWS", from: "Person", to: "Person", properties: [] }]
    render(
      <OntologyGraphCanvas
        ontology={ontology}
        onSelectEntity={noop}
        onSelectRelationship={noop}
        onAddEntity={noop}
        onConnect={noop}
      />,
    )
    const node = await screen.findByRole("button", { name: "Person" })
    const edge = await screen.findByRole("button", { name: "KNOWS" })
    expect(node.className).toMatch(/\btext-sm\b/)
    expect(edge.className).toMatch(/\btext-sm\b/)
    await expect
      .poll(() => {
        const transform = document.querySelector(".react-flow__viewport")?.getAttribute("style") ?? ""
        const match = /scale\(([\d.]+)\)/.exec(transform) ?? /matrix\(([\d.]+)/.exec(transform)
        return match ? Number(match[1]) : 1
      })
      .toBeLessThanOrEqual(1)
  })
})
