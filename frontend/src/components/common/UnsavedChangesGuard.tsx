import { useEffect } from "react"
import { useBlocker } from "react-router-dom"
import { ConfirmDialog } from "@/components/common/ConfirmDialog"

export function UnsavedChangesGuard({ dirty }: { dirty: boolean }) {
  const blocker = useBlocker(dirty)
  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (!dirty) return
      event.preventDefault()
      event.returnValue = ""
    }
    window.addEventListener("beforeunload", onBeforeUnload)
    return () => window.removeEventListener("beforeunload", onBeforeUnload)
  }, [dirty])

  return (
    <ConfirmDialog
      open={blocker.state === "blocked"}
      title="저장하지 않은 변경"
      description="이동하면 편집 중인 내용이 사라집니다."
      confirmLabel="이동"
      onCancel={() => blocker.reset?.()}
      onConfirm={() => blocker.proceed?.()}
    />
  )
}
