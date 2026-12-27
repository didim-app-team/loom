import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it, vi } from "vitest"
import { AsyncState } from "./AsyncState"
import { ConfirmDialog } from "./ConfirmDialog"
import { ConflictDialog } from "./ConflictDialog"

describe("AsyncState", () => {
  it("renders loading, error retry, and empty states", async () => {
    const user = userEvent.setup()
    const retry = vi.fn()
    const { rerender } = render(<AsyncState loading>본문</AsyncState>)
    expect(screen.getByText("불러오는 중…")).toBeInTheDocument()
    rerender(
      <AsyncState error="실패" onRetry={retry}>
        본문
      </AsyncState>,
    )
    await user.click(screen.getByRole("button", { name: "다시 시도" }))
    expect(retry).toHaveBeenCalled()
    rerender(
      <AsyncState empty emptyTitle="없음" emptyAction={<button type="button">만들기</button>}>
        본문
      </AsyncState>,
    )
    expect(screen.getByText("없음")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "만들기" })).toBeInTheDocument()
  })
})

describe("ConfirmDialog", () => {
  it("disables actions while pending and shows mutation errors", () => {
    render(
      <ConfirmDialog
        open
        title="삭제"
        description="지웁니다"
        pending
        error="서버 오류"
        onCancel={() => undefined}
        onConfirm={() => undefined}
      />,
    )
    expect(screen.getByRole("button", { name: "삭제" })).toBeDisabled()
    expect(screen.getByText("서버 오류")).toBeInTheDocument()
  })
})

describe("ConflictDialog", () => {
  it("keeps loadedRevision when the user keeps local edits", async () => {
    const user = userEvent.setup()
    const onKeep = vi.fn()
    render(
      <ConflictDialog
        open
        loadedRevision={4}
        serverRevision={5}
        onRestore={() => undefined}
        onKeepLocal={onKeep}
        onOverwrite={() => undefined}
      />,
    )
    expect(screen.getByText(/revision 4/)).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "로컬 편집 유지" }))
    expect(onKeep).toHaveBeenCalled()
  })
})
