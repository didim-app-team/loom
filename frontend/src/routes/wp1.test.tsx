import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it } from "vitest"
import { db, seedMapping, seedStore, seedTenant } from "@/test/db"
import { renderApp } from "@/test/render"
import { useWorkspace } from "@/stores/workspace"

function sidebar() {
  return within(document.querySelector('[data-sidebar="sidebar"]') as HTMLElement)
}

describe("AppShell", () => {
  it("keeps list and tenant home inactive on child routes and shows breadcrumbs", async () => {
    seedTenant()
    renderApp("/t/acme/ontology")
    expect(await screen.findByRole("navigation", { name: "breadcrumb" })).toHaveTextContent("온톨로지")
    expect(sidebar().getByRole("link", { name: "테넌트 목록" })).not.toHaveAttribute("aria-current", "page")
    expect(sidebar().getByRole("link", { name: "홈" })).not.toHaveAttribute("aria-current", "page")
    expect(sidebar().getByRole("link", { name: "온톨로지" })).toHaveAttribute("aria-current", "page")
    expect((document.querySelector('[data-slot="sidebar-wrapper"]') as HTMLElement).style.getPropertyValue("--sidebar-width")).toBe(
      "12rem",
    )
  })

  it("shows only the tenant list link on the global page", async () => {
    seedTenant({ id: "acme", name: "Acme Corp" })
    seedTenant({ id: "beta", name: "Beta" })
    renderApp("/")
    expect(await screen.findByRole("link", { name: "acme" })).toBeInTheDocument()
    expect(sidebar().getByRole("link", { name: "테넌트 목록" })).toHaveAttribute("aria-current", "page")
    expect(sidebar().queryByRole("link", { name: "Acme Corp" })).not.toBeInTheDocument()
    expect(sidebar().queryByRole("link", { name: "홈" })).not.toBeInTheDocument()
  })

  it("labels the current tenant with its display name and hides other tenants", async () => {
    seedTenant({ id: "acme", name: "Acme Corp" })
    seedTenant({ id: "beta", name: "Beta" })
    renderApp("/t/acme/ontology")
    expect(await screen.findByRole("link", { name: "Acme Corp" })).toBeInTheDocument()
    expect(screen.getByRole("navigation", { name: "breadcrumb" })).toHaveTextContent("테넌트 목록Acme Corp온톨로지")
    expect(sidebar().getByText("Acme Corp")).toBeInTheDocument()
    expect(sidebar().queryByText("Beta")).not.toBeInTheDocument()
    expect(sidebar().queryByText("acme")).not.toBeInTheDocument()
    expect(sidebar().queryByRole("link", { name: "Acme Corp" })).not.toBeInTheDocument()
    expect(sidebar().getByRole("link", { name: "홈" })).toBeInTheDocument()
    expect(sidebar().getByRole("link", { name: "온톨로지" })).toBeInTheDocument()
    expect(sidebar().getByRole("link", { name: "스토어" })).toBeInTheDocument()
  })

  it("shows a dirty badge", async () => {
    seedTenant()
    renderApp("/t/acme/ontology")
    expect(await screen.findByRole("heading", { name: "온톨로지" })).toBeInTheDocument()
    useWorkspace.setState({ ontologyDirty: true })
    expect(await screen.findByText("미저장")).toBeInTheDocument()
  })
})

describe("TenantsPage", () => {
  it("shows empty state, search, and zod errors", async () => {
    const user = userEvent.setup()
    renderApp("/")
    expect(await screen.findByText("테넌트가 없습니다. 아래에서 생성하세요.")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "생성" }))
    expect(await screen.findByText("테넌트 id 규칙")).toBeInTheDocument()
    expect(screen.getByText("이름 필요")).toBeInTheDocument()
  })

  it("filters, creates, and deletes with confirm or server error", async () => {
    const user = userEvent.setup()
    seedTenant({ id: "acme", name: "Acme" })
    seedTenant({ id: "beta", name: "Beta" })
    renderApp("/")
    expect(await screen.findByRole("link", { name: "acme" })).toBeInTheDocument()
    await user.type(screen.getByLabelText("검색"), "beta")
    expect(screen.queryByRole("link", { name: "acme" })).not.toBeInTheDocument()
    expect(screen.getByRole("link", { name: "beta" })).toBeInTheDocument()
    await user.clear(screen.getByLabelText("검색"))
    await user.type(screen.getByLabelText("id"), "gamma")
    await user.type(screen.getByLabelText("이름"), "Gamma")
    await user.click(screen.getByRole("button", { name: "생성" }))
    expect(await screen.findByRole("link", { name: "gamma" })).toBeInTheDocument()

    await user.click(screen.getAllByRole("button", { name: "삭제" })[0])
    await user.click(screen.getByRole("button", { name: "취소" }))
    expect(screen.getByRole("link", { name: "acme" })).toBeInTheDocument()

    db.deleteTenantError = "삭제 실패"
    await user.click(screen.getAllByRole("button", { name: "삭제" })[0])
    await user.click(screen.getByRole("button", { name: "삭제" }))
    expect(await screen.findByText("삭제 실패")).toBeInTheDocument()
    db.deleteTenantError = null
    await user.click(screen.getByRole("button", { name: "삭제" }))
    await waitFor(() => expect(screen.queryByRole("link", { name: "acme" })).not.toBeInTheDocument())
  })
})

describe("TenantHomePage", () => {
  it("shows retryable 404 instead of a stuck loading state", async () => {
    renderApp("/t/missing")
    expect(await screen.findByText("테넌트를 찾을 수 없습니다")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "다시 시도" })).toBeInTheDocument()
  })

  it("renames a tenant and filters validate issues", async () => {
    const user = userEvent.setup()
    seedTenant({ id: "acme", name: "Acme", ontology: { ontology_version: "0.1.0", entities: [{ name: "Person", id_keys: ["ext_id"], properties: [{ name: "ext_id", type: "string", required: true }] }], relationships: [] } })
    seedStore("acme", { id: "mem", ontology_version: "0.0.9" })
    seedMapping("acme", "mem", {
      store_id: "mem",
      ontology_version: "0.1.0",
      entities: [{ name: "Person", store_label: "Human", property_map: { ext_id: "id" } }],
      relationships: [],
    })
    db.validateIssues = [
      { code: "coverage_miss", path: "entities.Person", severity: "error", message: "unmapped" },
      { code: "snapshot_name_missing", path: "entities[0].store_label", severity: "warning", message: "missing" },
    ]
    renderApp("/t/acme")
    expect(await screen.findByText("핀 불일치")).toBeInTheDocument()
    await user.clear(screen.getByLabelText("이름"))
    await user.type(screen.getByLabelText("이름"), "Acme Corp")
    await user.click(screen.getByRole("button", { name: "이름 저장" }))
    expect(await screen.findByDisplayValue("Acme Corp")).toBeInTheDocument()
    expect(sidebar().getByText("Acme Corp")).toBeInTheDocument()
    expect(screen.getByRole("navigation", { name: "breadcrumb" })).toHaveTextContent("Acme Corp")

    await user.click(screen.getByRole("button", { name: "검증" }))
    expect(await screen.findByText("coverage_miss")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "warning" }))
    expect(screen.queryByText("coverage_miss")).not.toBeInTheDocument()
    expect(screen.getByText("snapshot_name_missing")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "entities[Person].store_label" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "entities[0].store_label" })).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "all" }))
    await user.click(screen.getByRole("button", { name: "entities.Person" }))
    expect(await screen.findByRole("heading", { name: "온톨로지" })).toBeInTheDocument()
  })

  it("shows success when validate returns no issues", async () => {
    const user = userEvent.setup()
    seedTenant()
    db.validateIssues = []
    renderApp("/t/acme")
    await user.click(await screen.findByRole("button", { name: "검증" }))
    expect(await screen.findByText("검증을 통과했습니다")).toBeInTheDocument()
  })
})
