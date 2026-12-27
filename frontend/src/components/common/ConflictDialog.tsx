import { useState } from "react"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

export function ConflictDialog({
  open,
  loadedRevision,
  serverRevision,
  onRestore,
  onKeepLocal,
  onOverwrite,
}: {
  open: boolean
  loadedRevision: number
  serverRevision: number
  onRestore: () => void
  onKeepLocal: () => void
  onOverwrite: () => void
}) {
  const [confirmOverwrite, setConfirmOverwrite] = useState(false)
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onKeepLocal()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>다른 저장이 있었습니다</DialogTitle>
        </DialogHeader>
        <p>
          편집 기준 revision {loadedRevision}, 서버 revision {serverRevision}. 서버 문서로 되돌리거나 로컬
          편집을 유지할 수 있습니다.
        </p>
        <p className="text-sm text-muted-foreground">최신 revision으로 자동 재시도하지 않습니다.</p>
        {confirmOverwrite ? (
          <p className="text-sm text-destructive">최신 서버 버전을 덮어씁니다. 계속할까요?</p>
        ) : null}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onKeepLocal}>
            로컬 편집 유지
          </Button>
          <Button type="button" variant="outline" onClick={onRestore}>
            서버 문서로 되돌리기
          </Button>
          {confirmOverwrite ? (
            <Button type="button" variant="destructive" onClick={onOverwrite}>
              덮어쓰기 저장
            </Button>
          ) : (
            <Button type="button" onClick={() => setConfirmOverwrite(true)}>
              최신 서버 버전 덮어쓰기
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
