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
    expect(await screen.findByText("접속 주소 규칙")).toBeInTheDocument()
    expect(screen.getByText("사용자명 필수")).toBeInTheDocument()
    expect(screen.getByText("비밀번호 필수")).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText("kind"), "memory")
    expect(screen.queryByText("접속 주소 규칙")).not.toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText("kind"), "neo4j")
    await user.type(screen.getByLabelText("접속 주소"), "neo4j://localhost:7687")
    await user.type(screen.getByLabelText("사용자명"), "neo4j")
    await user.type(screen.getByLabelText("비밀번호"), "pw")
    expect(screen.getByLabelText("비밀번호")).toHaveAttribute("type", "password")
    await user.click(screen.getByRole("button", { name: "등록 확인" }))
    expect(await screen.findByRole("link", { name: "neo" })).toBeInTheDocument()
    expect(screen.getByText("neo4j")).toBeInTheDocument()
    expect(db.stores.find((s) => s.id === "neo")?.connection).toEqual({
      url: "neo4j://localhost:7687",
      user: "neo4j",
      secret_set: true,
    })
  })

  it("registers and edits a Qdrant embedding", async () => {
    const user = userEvent.setup()
    seedTenant()
    renderApp("/t/acme/stores")
    await user.click(await screen.findByRole("button", { name: "등록" }))
    expect(screen.queryByLabelText("임베딩 주소")).not.toBeInTheDocument()
    await user.type(screen.getByLabelText("id"), "emb")
    await user.selectOptions(screen.getByLabelText("kind"), "qdrant")
    await user.type(screen.getByLabelText("접속 주소"), "http://localhost:6333")
    await user.type(screen.getByLabelText("컬렉션"), "acme")
    await user.type(screen.getByLabelText("임베딩 주소"), "http://localhost:11434/v1")
    await user.click(screen.getByRole("button", { name: "등록 확인" }))
    expect(await screen.findByText("임베딩 모델 필수")).toBeInTheDocument()
    await user.type(screen.getByLabelText("임베딩 모델"), "gemma")
    await user.type(screen.getByLabelText("임베딩 API 키"), "k")
    await user.click(screen.getByRole("button", { name: "등록 확인" }))
    await user.click(await screen.findByRole("link", { name: "emb" }))
    const store = db.stores.find((s) => s.id === "emb")!
    expect(store.embedding).toEqual({ url: "http://localhost:11434/v1", model: "gemma", secret_set: true })
    expect(await screen.findByRole("region", { name: "접속 정보" })).toHaveTextContent("gemma")

    await user.click(screen.getByRole("button", { name: "접속 수정" }))
    expect(screen.getByLabelText("임베딩 모델")).toHaveValue("gemma")
    await user.clear(screen.getByLabelText("임베딩 주소"))
    await user.type(screen.getByLabelText("임베딩 주소"), "http://other/v1")
    await user.click(screen.getByRole("button", { name: "수정 저장" }))
    expect(await screen.findByText("임베딩 주소를 바꾸면 임베딩 API 키 입력이 필요합니다")).toBeInTheDocument()
    await user.click(screen.getByLabelText("저장된 임베딩 API 키 지우기"))
    await user.click(screen.getByRole("button", { name: "수정 저장" }))
    await waitFor(() => expect(store.embedding).toEqual({ url: "http://other/v1", model: "gemma", secret_set: false }))

    await user.click(await screen.findByRole("button", { name: "접속 수정" }))
    await user.clear(screen.getByLabelText("임베딩 주소"))
    await user.clear(screen.getByLabelText("임베딩 모델"))
    await user.click(screen.getByRole("button", { name: "수정 저장" }))
    await waitFor(() => expect(store.embedding).toBeUndefined())
  })

  it("edits a pgvector embedding", async () => {
    const user = userEvent.setup()
    seedTenant()
    const store = seedStore("acme", { id: "pg" })
    store.kind = "pgvector"
    store.connection = { url: "postgresql://localhost:5432/db", user: "postgres", secret_set: false }
    renderApp("/t/acme/stores/pg")
    await user.click(await screen.findByRole("button", { name: "접속 수정" }))
    await user.type(screen.getByLabelText("임베딩 주소"), "http://localhost:11434/v1")
    await user.type(screen.getByLabelText("임베딩 모델"), "gemma")
    await user.click(screen.getByRole("button", { name: "수정 저장" }))
    await waitFor(() => expect(screen.getByRole("region", { name: "접속 정보" })).toHaveTextContent("gemma"))
  })

  it("registers a vector search store with a collection", async () => {
    const user = userEvent.setup()
    seedTenant()
    renderApp("/t/acme/stores")
    await user.click(await screen.findByRole("button", { name: "등록" }))
    const vector = screen.getByRole("group", { name: "벡터 검색" })
    expect(vector).toContainElement(screen.getByRole("option", { name: "pgvector" }))
    expect(vector).toContainElement(screen.getByRole("option", { name: "Qdrant" }))
    await user.type(screen.getByLabelText("id"), "vec")
    await user.selectOptions(screen.getByLabelText("kind"), "qdrant")
    await user.type(screen.getByLabelText("접속 주소"), "http://localhost:6333")
    await user.click(screen.getByRole("button", { name: "등록 확인" }))
    expect(await screen.findByText("컬렉션 규칙")).toBeInTheDocument()
    await user.type(screen.getByLabelText("컬렉션"), "acme-entities")
    await user.click(screen.getByRole("button", { name: "등록 확인" }))
    expect(await screen.findByRole("link", { name: "vec" })).toBeInTheDocument()
    expect(db.stores.find((s) => s.id === "vec")).toMatchObject({
      kind: "qdrant",
      connection: { url: "http://localhost:6333", secret_set: false },
      namespace: "acme-entities",
    })
  })

  it("labels the namespace by store kind and sends it when given", async () => {
    const user = userEvent.setup()
    seedTenant()
    renderApp("/t/acme/stores")
    await user.click(await screen.findByRole("button", { name: "등록" }))
    const labels: Record<string, string> = {
      neo4j: "데이터베이스",
      memgraph: "데이터베이스",
      puppygraph: "그래프",
      hydradb: "그래프",
      qdrant: "컬렉션",
      pgvector: "스키마",
    }
    for (const [kind, label] of Object.entries(labels)) {
      await user.selectOptions(screen.getByLabelText("kind"), kind)
      expect(screen.getByLabelText(label)).toBeInTheDocument()
    }
    await user.type(screen.getByLabelText("id"), "pg")
    await user.type(screen.getByLabelText("접속 주소"), "postgresql://localhost:5432/postgres")
    await user.type(screen.getByLabelText("사용자명"), "postgres")
    await user.type(screen.getByLabelText("스키마"), "bad name")
    await user.click(screen.getByRole("button", { name: "등록 확인" }))
    expect(await screen.findByText("스키마 규칙")).toBeInTheDocument()
    await user.clear(screen.getByLabelText("스키마"))
    await user.type(screen.getByLabelText("스키마"), "acme")
    await user.click(screen.getByRole("button", { name: "등록 확인" }))
    expect(await screen.findByRole("link", { name: "pg" })).toBeInTheDocument()
    expect(db.stores.find((s) => s.id === "pg")?.namespace).toBe("acme")
  })

  it("shows the connection fields each store kind needs", async () => {
    const user = userEvent.setup()
    seedTenant()
    renderApp("/t/acme/stores")
    await user.click(await screen.findByRole("button", { name: "등록" }))
    const expected: Record<string, [boolean, string]> = {
      neo4j: [true, "비밀번호"],
      memgraph: [true, "비밀번호"],
      puppygraph: [true, "비밀번호"],
      hydradb: [false, "인증 토큰"],
      pgvector: [true, "비밀번호"],
      qdrant: [false, "API 키"],
    }
    for (const [kind, [hasUser, secret]] of Object.entries(expected)) {
      await user.selectOptions(screen.getByLabelText("kind"), kind)
      expect(screen.getByLabelText("접속 주소")).toBeInTheDocument()
      expect(screen.queryByLabelText("사용자명") !== null).toBe(hasUser)
      expect(screen.getByLabelText(secret)).toBeInTheDocument()
    }
    await user.selectOptions(screen.getByLabelText("kind"), "memory")
    expect(screen.queryByLabelText("접속 주소")).not.toBeInTheDocument()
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
    expect(screen.queryByRole("button", { name: "접속 수정" })).not.toBeInTheDocument()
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

  it("shows and edits the connection of a live store", async () => {
    const user = userEvent.setup()
    seedTenant({ ontology: personOntology() })
    const store = seedStore("acme", { id: "neo" })
    store.kind = "neo4j"
    store.connection = { url: "bolt://localhost:7687", user: "neo4j", secret_set: true }
    store.namespace = "acme"
    seedMapping("acme", "neo", {
      store_id: "neo",
      ontology_version: "0.1.0",
      entities: [{ name: "Person", store_label: "Human", property_map: { ext_id: "id" } }],
      relationships: [],
    })
    db.schemas[schemaKey("acme", "neo")] = { store_id: "neo", captured_at: "2026-12-27T00:00:00Z", labels: [], relationship_types: [] }
    renderApp("/t/acme/stores/neo")
    const info = await screen.findByRole("region", { name: "접속 정보" })
    expect(info).toHaveTextContent("bolt://localhost:7687")
    expect(info).toHaveTextContent("설정됨")
    expect(info).toHaveTextContent("acme")

    await user.click(screen.getByRole("button", { name: "접속 수정" }))
    expect(screen.getByLabelText("접속 주소")).toHaveValue("bolt://localhost:7687")
    expect(screen.getByLabelText("비밀번호")).toHaveValue("")
    await user.clear(screen.getByLabelText("접속 주소"))
    await user.type(screen.getByLabelText("접속 주소"), "bolt://other:7687")
    await user.click(screen.getByRole("button", { name: "수정 저장" }))
    expect(await screen.findByText("주소나 사용자명을 바꾸면 비밀번호 입력이 필요합니다")).toBeInTheDocument()
    await user.type(screen.getByLabelText("비밀번호"), "next")
    await user.click(screen.getByRole("button", { name: "수정 저장" }))
    await waitFor(() => expect(screen.getByRole("region", { name: "접속 정보" })).toHaveTextContent("bolt://other:7687"))
    expect(await screen.findByText(/스키마 스냅샷이 없습니다/)).toBeInTheDocument()
    expect(screen.getByText(/매핑을 확인하세요/)).toBeInTheDocument()
  })

  it("keeps or clears an optional secret when editing", async () => {
    const user = userEvent.setup()
    seedTenant()
    const store = seedStore("acme", { id: "vec" })
    store.kind = "qdrant"
    store.connection = { url: "http://localhost:6333", secret_set: true }
    store.namespace = "acme"
    renderApp("/t/acme/stores/vec")
    await user.click(await screen.findByRole("button", { name: "접속 수정" }))
    await user.clear(screen.getByLabelText("컬렉션"))
    await user.type(screen.getByLabelText("컬렉션"), "other")
    await user.click(screen.getByRole("button", { name: "수정 저장" }))
    await waitFor(() => expect(store.namespace).toBe("other"))
    expect(store.connection?.secret_set).toBe(true)
    await user.click(await screen.findByRole("button", { name: "접속 수정" }))
    await user.click(screen.getByLabelText("저장된 API 키 지우기"))
    await user.click(screen.getByRole("button", { name: "수정 저장" }))
    await waitFor(() => expect(store.connection?.secret_set).toBe(false))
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
