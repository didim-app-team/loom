import { Link } from "react-router-dom"
import type { IngestSpec } from "@/api/types"
import { Button } from "@/components/ui/button"

export type IngestBlock =
  | { kind: "ok"; spec: IngestSpec }
  | { kind: "no_mapping" }
  | { kind: "pin_mismatch" }
  | { kind: "required_unmapped"; missing: string[] }

export function IngestSpecViewer({
  tenantId,
  storeId,
  block,
}: {
  tenantId: string
  storeId: string
  block: IngestBlock | null
}) {
  if (!block) return null
  if (block.kind === "ok") {
    const text = JSON.stringify(block.spec, null, 2)
    return (
      <div className="space-y-2">
        <div className="flex gap-2">
          <Button type="button" variant="outline" onClick={() => void navigator.clipboard.writeText(text)}>
            복사
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              const blob = new Blob([text], { type: "application/json" })
              const url = URL.createObjectURL(blob)
              const a = document.createElement("a")
              a.href = url
              a.download = `${storeId}-ingest-spec.json`
              a.click()
              URL.revokeObjectURL(url)
            }}
          >
            다운로드
          </Button>
        </div>
        <pre className="overflow-auto rounded-lg border p-3 text-xs">{text}</pre>
      </div>
    )
  }
  const message =
    block.kind === "no_mapping"
      ? "매핑이 없어 ingest-spec을 만들 수 없습니다"
      : block.kind === "pin_mismatch"
        ? "핀이 테넌트 버전과 다릅니다"
        : "required 속성이 매핑되지 않았습니다"
  return (
    <div className="space-y-2">
      <p className="text-sm text-destructive">{message}</p>
      {block.kind === "required_unmapped"
        ? block.missing.map((item) => (
            <p key={item} className="text-sm">
              {item}
            </p>
          ))
        : null}
      <Button nativeButton={false} variant="outline" render={<Link to={`/t/${tenantId}/stores/${storeId}/mapping`} />}>
        매핑 편집
      </Button>
    </div>
  )
}
