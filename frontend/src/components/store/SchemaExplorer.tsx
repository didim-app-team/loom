import type { StoreSchema } from "@/api/types"

export function SchemaExplorer({
  schema,
  missing,
}: {
  schema?: StoreSchema
  missing: boolean
}) {
  if (missing) {
    return <p className="text-muted-foreground">스키마 스냅샷이 없습니다. introspect를 실행하세요.</p>
  }
  if (!schema) return null
  if (schema.labels.length === 0 && schema.relationship_types.length === 0) {
    return <p>빈 스냅샷 · {schema.captured_at}</p>
  }
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">스냅샷 {schema.captured_at}</p>
      {schema.labels.map((label) => (
        <div key={label.name} className="rounded-lg border p-3">
          <p className="font-medium">{label.name}</p>
          <p className="text-sm">key_candidates: {label.key_candidates.join(", ") || "없음"}</p>
          <ul className="text-sm">
            {label.properties.map((prop) => (
              <li key={prop.name}>
                {prop.name}: {prop.types.join(", ")}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {schema.relationship_types.map((rel) => (
        <div key={rel.name} className="rounded-lg border p-3">
          <p className="font-medium">{rel.name}</p>
          <p className="text-sm">
            {rel.from_labels.join(", ")} → {rel.to_labels.join(", ")}
          </p>
        </div>
      ))}
    </div>
  )
}
