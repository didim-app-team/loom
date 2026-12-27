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
  it("does not flash empty mapping while loading and can add or delete rows", async () => {
    const user = userEvent.setup()
    seedMapped()
    renderApp("/t/acme/stores/mem/mapping")
    expect(screen.queryByText("매핑이 없습니다")).not.toBeInTheDocument()
    expect(await screen.findByRole("heading", { name: "매핑 mem" })).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText("엔티티 매핑 추가"), "Person")
    await user.click(screen.getByRole("button", { name: "엔티티 매핑 추가" }))
    expect(screen.getByLabelText("store_label 0")).toBeInTheDocument()
    expect(screen.getByLabelText("store_label 0")).toHaveAttribute("id", "field-entities-0-store_label")
    await user.click(screen.getByRole("button", { name: "엔티티 매핑 삭제 0" }))
    expect(screen.queryByLabelText("store_label 0")).not.toBeInTheDocument()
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
    await waitFor(() => {
      const body = captured as { mappings: { store_id: string }[] }
      expect(body.mappings.map((m) => m.store_id).sort()).toEqual(["mem", "other"])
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
