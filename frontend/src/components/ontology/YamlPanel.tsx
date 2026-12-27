import { useState } from "react"
import type { Issue } from "@/api/client"
import { IssueList } from "@/components/common/IssueList"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

export function YamlPanel({
  yaml,
  issues,
  names,
  onYamlChange,
  onExport,
  onImport,
}: {
  yaml: string
  issues: Issue[]
  names?: { entities?: { name: string }[]; relationships?: { name: string }[] }
  onYamlChange: (value: string) => void
  onExport: () => void
  onImport: () => void
}) {
  const [confirm, setConfirm] = useState(false)

  async function download() {
    const blob = new Blob([yaml], { type: "text/yaml" })
    const url = URL.createObjectURL(blob)
    const a = document.createElement("a")
    a.href = url
    a.download = "ontology.yaml"
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <section className="space-y-2">
      <h2 className="text-lg font-medium">YAML</h2>
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" onClick={onExport}>
          보내기
        </Button>
        <Button type="button" variant="outline" onClick={() => setConfirm(true)}>
          가져오기
        </Button>
        <Button type="button" variant="outline" onClick={() => void navigator.clipboard.writeText(yaml)}>
          복사
        </Button>
        <Button type="button" variant="outline" onClick={() => void download()}>
          다운로드
        </Button>
        <label className="inline-flex h-8 items-center rounded-lg border px-2 text-sm">
          업로드
          <input
            type="file"
            accept=".yaml,.yml,text/yaml"
            className="sr-only"
            onChange={async (e) => {
              const file = e.target.files?.[0]
              if (file) onYamlChange(await file.text())
            }}
          />
        </label>
      </div>
      <Textarea value={yaml} onChange={(e) => onYamlChange(e.target.value)} rows={12} />
      <IssueList issues={issues} names={names} />
      <Dialog open={confirm} onOpenChange={setConfirm}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>YAML 가져오기</DialogTitle>
          </DialogHeader>
          <p>현재 온톨로지를 YAML 내용으로 바꿉니다.</p>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setConfirm(false)}>
              취소
            </Button>
            <Button
              type="button"
              onClick={() => {
                setConfirm(false)
                onImport()
              }}
            >
              가져오기 확인
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}
