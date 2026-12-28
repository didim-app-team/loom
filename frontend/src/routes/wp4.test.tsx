import { screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { http, HttpResponse } from "msw"
import { describe, expect, it } from "vitest"
import { db, personOntology, schemaKey, seedMapping, seedStore, seedTenant } from "@/test/db"
import { renderApp } from "@/test/render"
import { server } from "@/test/handlers"

function seedMapped() {
  seedTenant({ ontology: personOntology() })
  seedStore("acme", { id: "mem" })
  seedStore("acme", { id: "other" })
  seedMapping("acme", "other", {
    store_id: "other",
    ontology_version: "0.1.0",
    entities: [{ name: "Person", store_label: "Human", property_map: { ext_id: "id" } }],
    relationships: [],
  })
}

describe("MappingPage", () => {
  it("does not flash empty mapping while loading and lists ontology types", async () => {
    const user = userEvent.setup()
    seedMapped()
    renderApp("/t/acme/stores/mem/mapping")
    expect(screen.queryByText("매핑이 없습니다")).not.toBeInTheDocument()
    expect(await screen.findByRole("heading", { name: "매핑 mem" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "엔티티 매핑 추가" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "관계 매핑 추가" })).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Person 미매핑" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Organization 미매핑" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "WORKS_AT 미매핑" })).toBeInTheDocument()
    expect(screen.getByLabelText("store_label 0")).toHaveAttribute("id", "field-entities-0-store_label")
    await user.click(screen.getByRole("button", { name: "Organization 미매핑" }))
    expect(screen.getByLabelText("store_label 1")).toBeInTheDocument()
    expect(screen.queryByLabelText("store_label 0")).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Person 미매핑" }))
    await user.type(screen.getByLabelText("store_label 0"), "Human")
    expect(screen.getByRole("button", { name: "Person 매핑됨" })).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "엔티티 매핑 지우기 0" }))
    expect(screen.getByLabelText("store_label 0")).toHaveValue("")
    expect(screen.getByRole("button", { name: "Person 미매핑" })).toBeInTheDocument()
  })

  it("lists only entities for a vector search store", async () => {
    seedTenant({ ontology: personOntology() })
    seedStore("acme", { id: "vec" }).kind = "pgvector"
    renderApp("/t/acme/stores/vec/mapping")
    expect(await screen.findByRole("button", { name: "Person 미매핑" })).toBeInTheDocument()
    expect(screen.queryByRole("heading", { name: "관계" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "WORKS_AT 미매핑" })).not.toBeInTheDocument()
  })

  it("saves a pgvector vector column with only id_keys", async () => {
    const user = userEvent.setup()
    seedTenant({ ontology: personOntology() })
    seedStore("acme", { id: "vec" }).kind = "pgvector"
    renderApp("/t/acme/stores/vec/mapping")
    await user.type(await screen.findByLabelText("벡터 컬럼"), "embedding")
    expect(screen.queryByLabelText("타입 구분 필드")).not.toBeInTheDocument()
    expect(screen.queryByLabelText("Person name")).not.toBeInTheDocument()
    await user.type(screen.getByLabelText("store_label 0"), "people")
    await user.type(screen.getByLabelText("Person ext_id"), "id")
    await user.click(screen.getByRole("button", { name: "저장" }))
    await waitFor(() => expect(db.mappings[schemaKey("acme", "vec")]?.vector).toEqual({ vector_name: "embedding" }))
  })

  it("saves Qdrant vector fields with only id_keys", async () => {
    const user = userEvent.setup()
    seedTenant({ ontology: personOntology() })
    seedStore("acme", { id: "vec" }).kind = "qdrant"
    db.schemas[schemaKey("acme", "vec")] = {
      store_id: "vec",
      captured_at: "2026-12-27T00:00:00Z",
      labels: [{ name: "acme", properties: [{ name: "id", types: ["STRING"] }], key_candidates: [] }],
      relationship_types: [],
    }
    seedMapping("acme", "vec", {
      store_id: "vec",
      ontology_version: "0.1.0",
      entities: [{ name: "Person", store_label: "person", property_map: { ext_id: "id" } }],
      relationships: [],
      vector: { type_field: "kind" },
    })
    renderApp("/t/acme/stores/vec/mapping")
    expect(await screen.findByLabelText("타입 구분 필드")).toHaveValue("kind")
    expect(screen.getByLabelText("Person ext_id")).toHaveValue("id")
    expect(screen.queryByLabelText("Person name")).not.toBeInTheDocument()
    expect(screen.queryByText("snapshot_name_missing")).not.toBeInTheDocument()
    await user.type(screen.getByLabelText("벡터 이름"), "text")
    await user.click(screen.getByRole("button", { name: "저장" }))
    await waitFor(() =>
      expect(db.mappings[schemaKey("acme", "vec")].vector).toEqual({ type_field: "kind", vector_name: "text" }),
    )
    expect(await screen.findByText(/저장했습니다\. 핀/)).toBeInTheDocument()
    expect(screen.getByLabelText("벡터 이름")).toHaveValue("text")
  })

  it("maps relationship properties and keeps snapshot warnings after save", async () => {
    const user = userEvent.setup()
    seedMapped()
    db.schemas[schemaKey("acme", "mem")] = {
      store_id: "mem",
      captured_at: "2026-12-27T00:00:00Z",
      labels: [{ name: "Human", properties: [{ name: "id", types: ["STRING"] }], key_candidates: ["id"] }],
      relationship_types: [],
    }
    seedMapping("acme", "mem", {
      store_id: "mem",
      ontology_version: "0.1.0",
      entities: [
        { name: "Person", store_label: "Missing", property_map: { ext_id: "id", name: "name" } },
        { name: "Organization", store_label: "Org", property_map: { ext_id: "id" } },
      ],
      relationships: [{ name: "WORKS_AT", store_type: "WORKS_AT", property_map: {} }],
    })
    renderApp("/t/acme/stores/mem/mapping")
    expect((await screen.findAllByText("snapshot_name_missing")).length).toBeGreaterThan(0)
    await user.click(screen.getByRole("button", { name: "WORKS_AT 매핑됨" }))
    await user.type(screen.getByLabelText("WORKS_AT role"), "role")
    await user.click(screen.getByRole("button", { name: "저장" }))
    expect(await screen.findByText(/저장했습니다/)).toBeInTheDocument()
    expect(screen.getAllByText("snapshot_name_missing").length).toBeGreaterThan(0)
  })

  it("sends merged draft mappings and splits store coverage notices", async () => {
    const user = userEvent.setup()
    seedMapped()
    let captured: unknown
    server.use(
      http.post("/api/tenants/:tid/validate", async ({ request }) => {
        captured = await request.json()
        return HttpResponse.json({
          ok: false,
          issues: [
            { code: "missing_id_key", path: "entities[0].property_map.ext_id", severity: "error", message: "need key" },
            { code: "coverage_miss", path: "entities.Organization", severity: "error", message: "unmapped" },
          ],
        })
      }),
    )
    renderApp("/t/acme/stores/mem/mapping")
    await screen.findByRole("heading", { name: "매핑 mem" })
    await user.click(screen.getByRole("button", { name: "초안 검증" }))
    expect(await screen.findByText("매핑 문서 검증")).toBeInTheDocument()
    expect(screen.getByText("저장 후 스토어 동기화")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /entities\[Person\]\.property_map\.ext_id/ })).toBeInTheDocument()
    await waitFor(() => {
      const body = captured as { mappings: { store_id: string; mapping: { entities: { store_label: string }[] } }[] }
      expect(body.mappings.map((m) => m.store_id).sort()).toEqual(["mem", "other"])
      expect(body.mappings.find((m) => m.store_id === "mem")?.mapping.entities.every((e) => e.store_label)).toBe(true)
    })
  })

  it("blocks save without id_keys, handles 412 keep local, and blocks leave", async () => {
    const user = userEvent.setup()
    seedMapped()
    seedMapping("acme", "mem", {
      store_id: "mem",
      ontology_version: "0.1.0",
      entities: [{ name: "Person", store_label: "Human", property_map: { ext_id: "id" } }],
      relationships: [],
    })
    renderApp("/t/acme/stores/mem/mapping")
    await screen.findByLabelText("Person ext_id")
    await user.clear(screen.getByLabelText("Person ext_id"))
    await user.click(screen.getByRole("button", { name: "저장" }))
    expect(await screen.findByText("Person id_keys가 property_map에 없습니다")).toBeInTheDocument()

    await user.type(screen.getByLabelText("Person ext_id"), "id")
    db.nextMappingPut = "412"
    await user.click(screen.getByRole("button", { name: "저장" }))
    expect(await screen.findByText(/revision 1/)).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "로컬 편집 유지" }))
    expect(await screen.findByText("최신 서버 revision 2")).toBeInTheDocument()

    await user.clear(screen.getByLabelText("store_label 0"))
    await user.type(screen.getByLabelText("store_label 0"), "Human2")
    await user.click(screen.getByRole("link", { name: "홈" }))
    expect(await screen.findByText("저장하지 않은 변경")).toBeInTheDocument()
  })
})
