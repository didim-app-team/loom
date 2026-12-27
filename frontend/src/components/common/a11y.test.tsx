import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it } from "vitest"
import { renderApp } from "@/test/render"
import { ConfirmDialog } from "./ConfirmDialog"

describe("a11y", () => {
  it("traps confirm dialog semantics and labels the close control", () => {
    render(
      <ConfirmDialog
        open
        title="삭제"
        description="지웁니다"
        onCancel={() => undefined}
        onConfirm={() => undefined}
      />,
    )
    expect(screen.getByRole("dialog", { name: "삭제" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "취소" })).toBeInTheDocument()
  })
})

describe("form a11y", () => {
  it("links invalid tenant fields to error text", async () => {
    const user = userEvent.setup()
    renderApp("/")
    await user.click(await screen.findByRole("button", { name: "생성" }))
    const id = await screen.findByLabelText("id")
    expect(id).toHaveAttribute("aria-invalid", "true")
    const describedBy = id.getAttribute("aria-describedby")
    expect(describedBy).toBeTruthy()
    expect(document.getElementById(describedBy!)).toHaveTextContent("테넌트 id 규칙")
  })
})
