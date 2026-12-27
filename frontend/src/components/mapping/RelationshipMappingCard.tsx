import type { RelationshipType } from "@/schemas/ontology"
import type { StoreSchema } from "@/api/types"
import { fieldErrorId, fieldId } from "@/lib/issuePath"
import { fieldInvalid } from "@/lib/fieldInvalid"
import type { Issue } from "@/api/client"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

export function RelationshipMappingCard({
  index,
  name,
  storeType,
  propertyMap,
  relationship,
  schema,
  warnings,
  issues = [],
  endpointWarning,
  onType,
  onProp,
  onRemove,
}: {
  index: number
  name: string
  storeType: string
  propertyMap: Record<string, string>
  relationship?: RelationshipType
  schema?: StoreSchema
  warnings: string[]
  issues?: Issue[]
  endpointWarning?: string | null
  onType: (value: string) => void
  onProp: (prop: string, value: string) => void
  onRemove: () => void
}) {
  const types = schema?.relationship_types.map((r) => r.name) ?? []
  return (
    <div className="space-y-2 rounded-lg border p-4">
      <div className="flex items-center justify-between">
        <p className="font-medium">{name}</p>
        <Button type="button" variant="ghost" aria-label={`관계 매핑 지우기 ${index}`} onClick={onRemove}>
          지우기
        </Button>
      </div>
      {endpointWarning ? <p className="text-sm text-destructive">{endpointWarning}</p> : null}
      <Input
        id={fieldId(`relationships[${index}].store_type`)}
        aria-label={`store_type ${index}`}
        aria-invalid={fieldInvalid(issues, `relationships[${index}].store_type`)}
        aria-describedby={
          fieldInvalid(issues, `relationships[${index}].store_type`)
            ? fieldErrorId(`relationships[${index}].store_type`)
            : undefined
        }
        list={`rel-types-${index}`}
        value={storeType}
        onChange={(e) => onType(e.target.value)}
      />
      <datalist id={`rel-types-${index}`}>
        {types.map((type) => (
          <option key={type} value={type} />
        ))}
      </datalist>
      {warnings.includes(`relationships[${index}].store_type`) ? <Badge variant="secondary">snapshot_name_missing</Badge> : null}
      {(relationship?.properties ?? []).map((prop) => (
        <div key={prop.name} className="flex items-center gap-2">
          <span className="w-28 text-sm">{prop.name}</span>
          <Input
            id={fieldId(`relationships[${index}].property_map.${prop.name}`)}
            aria-label={`${name} ${prop.name}`}
            aria-invalid={fieldInvalid(issues, `relationships[${index}].property_map.${prop.name}`)}
            aria-describedby={
              fieldInvalid(issues, `relationships[${index}].property_map.${prop.name}`)
                ? fieldErrorId(`relationships[${index}].property_map.${prop.name}`)
                : undefined
            }
            value={propertyMap[prop.name] ?? ""}
            onChange={(e) => onProp(prop.name, e.target.value)}
          />
        </div>
      ))}
    </div>
  )
}
