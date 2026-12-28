import { screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it } from "vitest"
import { personOntology, seedMapping, seedStore, seedTenant } from "@/test/db"
import { renderApp } from "@/test/render"
import { db, schemaKey } from "@/test/db"

describe("StoresPage", () => {
  it("creates a live store and rejects a bad id", async () => {
    const user = userEvent.setup()
    seedTenant()
    renderApp("/t/acme/stores")
    expect(await screen.findByRole("heading", { name: "스토어" })).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "등록" }))
    await user.click(screen.getByRole("button", { name: "등록 확인" }))
    expect(await screen.findByText("스토어 id 규칙")).toBeInTheDocument()
    await user.type(screen.getByLabelText("id"), "neo")
    expect(screen.getByLabelText("kind")).toHaveValue("neo4j")
    expect(screen.getByRole("option", { name: "Memgraph" })).toBeInTheDocument()
    expect(screen.getByRole("option", { name: "PuppyGraph" })).toBeInTheDocument()
    expect(screen.getByRole("option", { name: "HydraDB" })).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "등록 확인" }))
    expect(await screen.findByText("dsn_env 규칙")).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText("kind"), "memory")
    expect(screen.queryByText("dsn_env 규칙")).not.toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText("kind"), "neo4j")
    await user.type(screen.getByLabelText("dsn_env"), "LOOM_STORE_NEO")
    await user.click(screen.getByRole("button", { name: "등록 확인" }))
    expect(await screen.findByRole("link", { name: "neo" })).toBeInTheDocument()
    expect(screen.getByText("neo4j")).toBeInTheDocument()
  })

  it("shows pin mismatch and confirms delete", async () => {
    const user = userEvent.setup()
    seedTenant({ ontology_version: "0.2.0" })
    seedStore("acme", { id: "mem", ontology_version: "0.1.0" })
    renderApp("/t/acme/stores")
    expect(await screen.findByText("핀 불일치")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "삭제" }))
    await user.click(screen.getByRole("button", { name: "취소" }))
    expect(screen.getByRole("link", { name: "mem" })).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "삭제" }))
    await user.click(screen.getByRole("button", { name: "삭제" }))
    await waitFor(() => expect(screen.queryByRole("link", { name: "mem" })).not.toBeInTheDocument())
  })
})

describe("StorePage", () => {
  it("introspects, shows schema states, and deletes store after confirm", async () => {
    const user = userEvent.setup()
    seedTenant({ ontology: personOntology() })
    seedStore("acme", { id: "mem" })
    renderApp("/t/acme/stores/mem")
    expect(await screen.findByText(/스키마 스냅샷이 없습니다/)).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "introspect" }))
    expect(await screen.findByText(/빈 스냅샷/)).toBeInTheDocument()
    db.schemas[schemaKey("acme", "mem")] = {
      store_id: "mem",
      captured_at: "2026-12-27T00:00:00Z",
      labels: [{ name: "Human", properties: [{ name: "id", types: ["STRING"] }], key_candidates: ["id"] }],
      relationship_types: [{ name: "KNOWS", from_labels: ["Human"], to_labels: ["Human"], properties: [] }],
    }
    await user.click(screen.getByRole("button", { name: "introspect" }))
    expect(await screen.findByText("Human")).toBeInTheDocument()
    expect(screen.getByText("key_candidates: id")).toBeInTheDocument()
    expect(screen.getByText("KNOWS")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "재핀" })).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "스토어 삭제" }))
    await user.click(screen.getByRole("button", { name: "삭제" }))
    expect(await screen.findByRole("heading", { name: "스토어" })).toBeInTheDocument()
  })

  it("confirms mapping delete", async () => {
    const user = userEvent.setup()
    seedTenant({ ontology: personOntology() })
    seedStore("acme", { id: "mem" })
    seedMapping("acme", "mem", {
      store_id: "mem",
      ontology_version: "0.1.0",
      entities: [{ name: "Person", store_label: "Human", property_map: { ext_id: "id" } }],
      relationships: [],
    })
    renderApp("/t/acme/stores/mem")
    await user.click(await screen.findByRole("button", { name: "매핑 삭제" }))
    await user.click(screen.getByRole("button", { name: "취소" }))
    expect(screen.getByRole("button", { name: "매핑 삭제" })).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "매핑 삭제" }))
    await user.click(screen.getByRole("button", { name: "삭제" }))
    expect(await screen.findByRole("button", { name: "재핀" })).toBeInTheDocument()
  })

  it("branches ingest-spec 409 causes", async () => {
    seedTenant({ ontology: personOntology() })
    seedStore("acme", { id: "mem" })
    const first = renderApp("/t/acme/stores/mem")
    expect(await screen.findByText("매핑이 없어 ingest-spec을 만들 수 없습니다")).toBeInTheDocument()
    first.unmount()

    seedMapping("acme", "mem", {
      store_id: "mem",
      ontology_version: "0.1.0",
      entities: [
        { name: "Person", store_label: "Human", property_map: { ext_id: "id" } },
        { name: "Organization", store_label: "Org", property_map: { ext_id: "id" } },
      ],
      relationships: [],
    })
    db.stores[0].ontology_version = "0.0.9"
    const second = renderApp("/t/acme/stores/mem")
    expect(await screen.findByText("핀이 테넌트 버전과 다릅니다")).toBeInTheDocument()
    second.unmount()

    db.stores[0].ontology_version = "0.1.0"
    db.mappings[schemaKey("acme", "mem")].entities[0].property_map = {}
    renderApp("/t/acme/stores/mem")
    expect(await screen.findByText("required 속성이 매핑되지 않았습니다")).toBeInTheDocument()
    expect(screen.getByText("Person.ext_id")).toBeInTheDocument()
  })
})
