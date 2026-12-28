import type { EntityType } from "@/schemas/ontology"
import type { StoreSchema } from "@/api/types"
import { fieldErrorId, fieldId } from "@/lib/issuePath"
import { fieldInvalid } from "@/lib/fieldInvalid"
import type { Issue } from "@/api/client"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

export function EntityMappingCard({
  index,
  name,
  storeLabel,
  propertyMap,
  entity,
  schema,
  warnings,
  issues = [],
  keysOnly,
  onLabel,
  onProp,
  onRemove,
}: {
  index: number
  name: string
  storeLabel: string
  propertyMap: Record<string, string>
  entity?: EntityType
  schema?: StoreSchema
  warnings: string[]
  issues?: Issue[]
  keysOnly?: boolean
  onLabel: (value: string) => void
  onProp: (prop: string, value: string) => void
  onRemove: () => void
}) {
  const labels = schema?.labels.map((l) => l.name) ?? []
  return (
    <div className="space-y-2 rounded-lg border p-4">
      <div className="flex items-center justify-between">
        <p className="font-medium">{name}</p>
        <Button type="button" variant="ghost" aria-label={`엔티티 매핑 지우기 ${index}`} onClick={onRemove}>
          지우기
        </Button>
      </div>
      <Input
        id={fieldId(`entities[${index}].store_label`)}
        aria-label={`store_label ${index}`}
        aria-invalid={fieldInvalid(issues, `entities[${index}].store_label`)}
        aria-describedby={
          fieldInvalid(issues, `entities[${index}].store_label`) ? fieldErrorId(`entities[${index}].store_label`) : undefined
        }
        list={`labels-${index}`}
        value={storeLabel}
        onChange={(e) => onLabel(e.target.value)}
      />
      <datalist id={`labels-${index}`}>
        {labels.map((label) => (
          <option key={label} value={label} />
        ))}
      </datalist>
      {warnings.includes(`entities[${index}].store_label`) ? <Badge variant="secondary">snapshot_name_missing</Badge> : null}
      {(entity?.properties ?? []).filter((prop) => !keysOnly || entity?.id_keys.includes(prop.name)).map((prop) => {
        const kind = entity?.id_keys.includes(prop.name) ? "id_keys" : prop.required ? "required" : "optional"
        return (
          <div key={prop.name} className="flex items-center gap-2">
            <span className="w-28 text-sm">
              {prop.name} <span className="text-muted-foreground">{kind}</span>
            </span>
            <Input
              id={fieldId(`entities[${index}].property_map.${prop.name}`)}
              aria-label={`${name} ${prop.name}`}
              aria-invalid={fieldInvalid(issues, `entities[${index}].property_map.${prop.name}`)}
              aria-describedby={
                fieldInvalid(issues, `entities[${index}].property_map.${prop.name}`)
                  ? fieldErrorId(`entities[${index}].property_map.${prop.name}`)
                  : undefined
              }
              value={propertyMap[prop.name] ?? ""}
              onChange={(e) => onProp(prop.name, e.target.value)}
            />
            {warnings.includes(`entities[${index}].property_map.${prop.name}`) ? (
              <Badge variant="secondary">snapshot_name_missing</Badge>
            ) : null}
          </div>
        )
      })}
    </div>
  )
}
