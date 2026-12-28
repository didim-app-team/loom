import { screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it } from "vitest"
import { db, personOntology, seedTenant } from "@/test/db"
import { renderApp } from "@/test/render"

async function openOntology() {
  seedTenant({ ontology: personOntology() })
  renderApp("/t/acme/ontology")
  expect(await screen.findByRole("heading", { name: "온톨로지" })).toBeInTheDocument()
}

async function selectNode(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(await screen.findByRole("button", { name }))
}

describe("OntologyPage", () => {
  it("opens the graph canvas as the main editor", async () => {
    await openOntology()
    expect(await screen.findByRole("application", { name: "온톨로지 그래프" })).toBeInTheDocument()
    expect(await screen.findByRole("button", { name: "Person" })).toBeInTheDocument()
    expect(await screen.findByRole("button", { name: "Organization" })).toBeInTheDocument()
    expect(screen.getByRole("tab", { name: "그래프" })).toHaveAttribute("aria-selected", "true")
    const add = screen.getByRole("button", { name: "엔티티 추가" })
    const toolbar = screen.getByRole("toolbar", { name: "온톨로지 보기" })
    expect(toolbar).toContainElement(screen.getByRole("tablist"))
    expect(toolbar).toContainElement(add)
    expect(screen.getByRole("application", { name: "온톨로지 그래프" })).not.toContainElement(add)
    expect(document.querySelector(".react-flow__edge-path")?.getAttribute("marker-end")).toMatch(/^url\(/)
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
    expect(screen.queryByLabelText("엔티티 0 이름")).not.toBeInTheDocument()
  })

  it("selects a node into the inspector and edits properties", async () => {
    const user = userEvent.setup()
    await openOntology()
    await selectNode(user, "Person")
    const dialog = await screen.findByRole("dialog", { name: "엔티티" })
    expect(dialog).toContainElement(await screen.findByLabelText("엔티티 0 이름"))
    expect(screen.getByLabelText("엔티티 0 이름")).toHaveValue("Person")
    expect(screen.queryByRole("heading", { name: "Person" })).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "속성 추가 Person" }))
    expect(screen.getByLabelText("Person 속성 2 이름")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "속성 삭제 Person 2" }))
    expect(screen.queryByLabelText("Person 속성 2 이름")).not.toBeInTheDocument()
    expect(screen.queryByText("id_keys")).not.toBeInTheDocument()
    expect(screen.getByRole("checkbox", { name: "Person 속성 0 키" })).toBeChecked()
    expect(screen.getByRole("checkbox", { name: "Person 속성 1 키" })).not.toBeChecked()
    await user.click(screen.getByRole("checkbox", { name: "Person 속성 1 키" }))
    expect(screen.getByRole("checkbox", { name: "Person 속성 1 required" })).toBeChecked()
    expect(screen.getByRole("checkbox", { name: "Person 속성 1 required" })).toHaveAttribute("aria-disabled", "true")
    expect(screen.queryByText(/id_keys name는 required여야 합니다/)).not.toBeInTheDocument()
    const propertyRow = screen.getByRole("group", { name: "Person 속성 1" })
    expect(propertyRow).toContainElement(screen.getByLabelText("Person 속성 1 이름"))
    expect(propertyRow).toContainElement(screen.getByLabelText("Person 속성 1 타입"))
    expect(propertyRow).toContainElement(screen.getByRole("checkbox", { name: "Person 속성 1 required" }))
    expect(propertyRow).toContainElement(screen.getByRole("checkbox", { name: "Person 속성 1 키" }))
    expect(propertyRow).not.toHaveTextContent("required")
    expect(screen.getByText("키")).toBeInTheDocument()
    expect(propertyRow).toContainElement(screen.getByRole("button", { name: "속성 삭제 Person 1" }))
    expect(screen.getByRole("button", { name: "속성 삭제 Person 1" })).toHaveTextContent(/^삭제$/)
    await user.keyboard("{Escape}")
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
    expect(screen.queryByLabelText("엔티티 0 이름")).not.toBeInTheDocument()
  })

  it("keeps key identity when a keyed property is renamed or removed", async () => {
    const user = userEvent.setup()
    await openOntology()
    await selectNode(user, "Person")
    await user.clear(screen.getByLabelText("Person 속성 0 이름"))
    await user.type(screen.getByLabelText("Person 속성 0 이름"), "person_id")
    expect(screen.getByRole("checkbox", { name: "Person 속성 0 키" })).toBeChecked()
    await user.click(screen.getByRole("button", { name: "속성 삭제 Person 0" }))
    expect(screen.queryByLabelText("Person 속성 0 이름")).toHaveValue("name")
    expect(screen.getByRole("checkbox", { name: "Person 속성 0 키" })).not.toBeChecked()
  })

  it("selects a relationship into the inspector", async () => {
    const user = userEvent.setup()
    await openOntology()
    await user.click(await screen.findByRole("button", { name: "WORKS_AT" }))
    const dialog = await screen.findByRole("dialog", { name: "관계" })
    expect(dialog).toContainElement(await screen.findByLabelText("관계 0 from"))
    expect(screen.getByLabelText("관계 0 from")).toHaveValue("Person")
    expect(screen.queryByRole("heading", { name: "WORKS_AT" })).not.toBeInTheDocument()
    expect(screen.getByLabelText("관계 0 to")).toHaveValue("Organization")
    const endpoints = screen.getByRole("group", { name: "관계 0 끝점" })
    expect(endpoints).toContainElement(screen.getByLabelText("관계 0 from"))
    expect(endpoints).toContainElement(screen.getByLabelText("관계 0 to"))
    expect(endpoints).toHaveTextContent("→")
    const relProperty = screen.getByRole("group", { name: "관계 0 속성 0" })
    expect(screen.getByText("이름")).toBeInTheDocument()
    expect(screen.getByText("타입")).toBeInTheDocument()
    expect(screen.getByText("필수")).toBeInTheDocument()
    expect(relProperty).not.toHaveTextContent("required")
    expect(screen.getByRole("button", { name: "관계 속성 삭제 0 0" })).toHaveTextContent(/^삭제$/)
    await user.click(screen.getByRole("button", { name: "관계 속성 추가 0" }))
    expect(screen.getByLabelText("관계 0 속성 1 이름")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "관계 속성 삭제 0 1" }))
    expect(screen.queryByLabelText("관계 0 속성 1 이름")).not.toBeInTheDocument()
  })

  it("adds an entity from the canvas toolbar", async () => {
    const user = userEvent.setup()
    await openOntology()
    await user.click(screen.getByRole("button", { name: "엔티티 추가" }))
    expect(await screen.findByRole("dialog", { name: "엔티티" })).toBeInTheDocument()
    expect(screen.queryByRole("heading", { name: "Entity" })).not.toBeInTheDocument()
    expect(screen.getByLabelText("엔티티 2 이름")).toHaveValue("Entity")
    await user.keyboard("{Escape}")
    expect(await screen.findByRole("button", { name: "Entity" })).toBeInTheDocument()
  })

  it("renames relationship endpoints when an entity name changes", async () => {
    const user = userEvent.setup()
    await openOntology()
    await selectNode(user, "Person")
    const name = screen.getByLabelText("엔티티 0 이름")
    await user.clear(name)
    await user.type(name, "Employee")
    await user.keyboard("{Escape}")
    expect(await screen.findByRole("button", { name: "Employee" })).toBeInTheDocument()
    await user.click(await screen.findByRole("button", { name: "WORKS_AT" }))
    expect(await screen.findByLabelText("관계 0 from")).toHaveValue("Employee")
  })

  it("keeps graph edges after switching away and back", async () => {
    const user = userEvent.setup()
    await openOntology()
    expect(await screen.findByRole("button", { name: "WORKS_AT" })).toBeInTheDocument()
    await user.click(screen.getByRole("tab", { name: "목록" }))
    await user.click(screen.getByRole("tab", { name: "그래프" }))
    expect(await screen.findByRole("button", { name: "WORKS_AT" })).toBeInTheDocument()
  })

  it("keeps a list view for keyboard editing", async () => {
    const user = userEvent.setup()
    await openOntology()
    await user.click(screen.getByRole("tab", { name: "목록" }))
    expect(screen.getByRole("button", { name: "Person" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Organization" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "WORKS_AT" })).toBeInTheDocument()
    expect(screen.queryByLabelText("엔티티 0 이름")).not.toBeInTheDocument()
    expect(screen.queryByLabelText("관계 0 from")).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Person" }))
    const entityDialog = await screen.findByRole("dialog", { name: "엔티티" })
    expect(entityDialog).toContainElement(screen.getByLabelText("엔티티 0 이름"))
    expect(screen.getByLabelText("엔티티 0 이름")).toHaveValue("Person")
    await user.keyboard("{Escape}")
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "WORKS_AT" }))
    const relDialog = await screen.findByRole("dialog", { name: "관계" })
    expect(relDialog).toContainElement(screen.getByLabelText("관계 0 from"))
    expect(screen.getByLabelText("관계 0 from")).toHaveValue("Person")
  })

  it("blocks save until version bump then saves", async () => {
    const user = userEvent.setup()
    await openOntology()
    await selectNode(user, "Person")
    await user.clear(screen.getByLabelText("Person 속성 1 이름"))
    await user.type(screen.getByLabelText("Person 속성 1 이름"), "full_name")
    await user.keyboard("{Escape}")
    await user.click(screen.getByRole("button", { name: "저장" }))
    expect(await screen.findByText("본문이 바뀌었으면 ontology_version을 올려야 합니다")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "+patch" }))
    await user.click(screen.getByRole("button", { name: "저장" }))
    expect(await screen.findByText("저장했습니다")).toBeInTheDocument()
  })

  it("separates draft document issues from coverage notices", async () => {
    const user = userEvent.setup()
    await openOntology()
    db.validateIssues = [
      { code: "invalid_name", path: "entities[0].name", severity: "error", message: "bad name" },
      { code: "coverage_miss", path: "entities.Person", severity: "error", message: "unmapped" },
    ]
    await user.click(screen.getByRole("button", { name: "초안 검증" }))
    expect(await screen.findByText("문서 검증")).toBeInTheDocument()
    expect(screen.getByText("저장 후 스토어 동기화")).toBeInTheDocument()
    expect(screen.getByText(/bad name/)).toBeInTheDocument()
    expect(screen.getByText(/unmapped/)).toBeInTheDocument()
  })

  it("shows zod errors and highlights server issue paths", async () => {
    const user = userEvent.setup()
    await openOntology()
    await selectNode(user, "Person")
    await user.clear(screen.getByLabelText("엔티티 0 이름"))
    await user.type(screen.getByLabelText("엔티티 0 이름"), "person")
    await user.keyboard("{Escape}")
    await user.click(screen.getByRole("button", { name: "저장" }))
    await selectNode(user, "person")
    expect(await screen.findByText("엔티티 이름 규칙")).toBeInTheDocument()
    expect(screen.getByLabelText("엔티티 0 이름")).toHaveAttribute("aria-invalid", "true")
    expect(screen.getByLabelText("엔티티 0 이름")).toHaveAttribute("aria-describedby")
  })

  it("highlights and focuses server issue paths", async () => {
    const user = userEvent.setup()
    await openOntology()
    db.ontologyPutIssues = [
      { code: "invalid_name", path: "entities[0].name", severity: "error", message: "server bad name" },
    ]
    await user.click(screen.getByRole("button", { name: "저장" }))
    expect((await screen.findAllByText(/server bad name/)).length).toBeGreaterThan(0)
    expect(await screen.findByRole("dialog", { name: "엔티티" })).toBeInTheDocument()
    expect(screen.getByLabelText("엔티티 0 이름")).toHaveAttribute("aria-invalid", "true")
    await user.keyboard("{Escape}")
    expect(screen.getByRole("button", { name: /entities\[Person\]\.name/ })).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: /entities\[Person\]\.name/ }))
    expect(await screen.findByRole("dialog", { name: "엔티티" })).toBeInTheDocument()
    expect(screen.getByLabelText("엔티티 0 이름")).toHaveFocus()
  })

  it("handles 412 restore, keep local, and explicit overwrite", async () => {
    const user = userEvent.setup()
    await openOntology()
    await user.click(screen.getByRole("button", { name: "+patch" }))
    db.nextOntologyPut = "412"
    await user.click(screen.getByRole("button", { name: "저장" }))
    expect(await screen.findByText(/revision 1/)).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "로컬 편집 유지" }))
    expect(await screen.findByText("최신 서버 revision 2")).toBeInTheDocument()
    expect(screen.getByDisplayValue("0.1.1")).toBeInTheDocument()

    db.nextOntologyPut = "412"
    await user.click(screen.getByRole("button", { name: "저장" }))
    await user.click(await screen.findByRole("button", { name: "서버 문서로 되돌리기" }))
    expect(await screen.findByDisplayValue("0.1.0")).toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "+patch" }))
    db.nextOntologyPut = "412"
    await user.click(screen.getByRole("button", { name: "저장" }))
    await user.click(await screen.findByRole("button", { name: "최신 서버 버전 덮어쓰기" }))
    await user.click(screen.getByRole("button", { name: "덮어쓰기 저장" }))
    expect(await screen.findByText("저장했습니다")).toBeInTheDocument()
  })

  it("blocks navigation when dirty", async () => {
    const user = userEvent.setup()
    await openOntology()
    await user.click(screen.getByRole("button", { name: "+patch" }))
    await user.click(screen.getByRole("link", { name: "홈" }))
    expect(await screen.findByText("저장하지 않은 변경")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "취소" }))
    expect(screen.getByRole("heading", { name: "온톨로지" })).toBeInTheDocument()
  })

  it("imports yaml with inline issues and success", async () => {
    const user = userEvent.setup()
    await openOntology()
    await user.click(screen.getByRole("tab", { name: "YAML" }))
    await user.click(screen.getByRole("button", { name: "보내기" }))
    expect(await screen.findByDisplayValue(/ontology_version/)).toBeInTheDocument()
    db.yamlPutIssues = [{ code: "invalid_name", path: "entities[0].name", severity: "error", message: "yaml bad" }]
    await user.click(screen.getByRole("button", { name: "가져오기" }))
    await user.click(screen.getByRole("button", { name: "가져오기 확인" }))
    expect(await screen.findByText(/yaml bad/)).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "가져오기" }))
    await user.click(screen.getByRole("button", { name: "가져오기 확인" }))
    await waitFor(() => expect(screen.queryByText(/yaml bad/)).not.toBeInTheDocument())
  })
})
