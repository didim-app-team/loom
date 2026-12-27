import type { UseFormReturn } from "react-hook-form"
import { PROPERTY_TYPES, type Ontology } from "@/schemas/ontology"
import type { Issue } from "@/api/client"
import { fieldErrorId, fieldId } from "@/lib/issuePath"
import { fieldInvalid } from "@/lib/fieldInvalid"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"

export function RelationshipEditor({
  form,
  issues,
  relationshipIndex,
}: {
  form: UseFormReturn<Ontology>
  issues: Issue[]
  relationshipIndex?: number
}) {
  const entities = form.watch("entities")
  const relationships = form.watch("relationships")
  const names = entities.map((e) => e.name)
  const visible =
    relationshipIndex === undefined
      ? relationships.map((rel, ri) => ({ rel, ri }))
      : relationships[relationshipIndex]
        ? [{ rel: relationships[relationshipIndex], ri: relationshipIndex }]
        : []

  return (
    <section className="space-y-3">
      {relationshipIndex === undefined ? (
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-medium">관계</h2>
          <Button
            type="button"
            variant="outline"
            onClick={() =>
              form.setValue(
                "relationships",
                [
                  ...relationships,
                  {
                    name: "WORKS_AT",
                    from: names[0] ?? "Person",
                    to: names[1] ?? names[0] ?? "Organization",
                    properties: [],
                  },
                ],
                { shouldDirty: true },
              )
            }
          >
            관계 추가
          </Button>
        </div>
      ) : null}
      {visible.map(({ rel, ri }) => (
        <div key={ri} className="space-y-2 rounded-lg border p-4">
          <div className="flex items-center gap-2">
            <Input
              id={fieldId(`relationships[${ri}].name`)}
              aria-label={`관계 ${ri} 이름`}
              aria-invalid={fieldInvalid(issues, `relationships[${ri}].name`)}
              aria-describedby={
                fieldInvalid(issues, `relationships[${ri}].name`) ? fieldErrorId(`relationships[${ri}].name`) : undefined
              }
              {...form.register(`relationships.${ri}.name`)}
            />
            <Button
              type="button"
              variant="ghost"
              onClick={() =>
                form.setValue(
                  "relationships",
                  relationships.filter((_, i) => i !== ri),
                  { shouldDirty: true },
                )
              }
            >
              삭제
            </Button>
          </div>
          <div role="group" aria-label={`관계 ${ri} 끝점`} className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2">
            <select
              id={fieldId(`relationships[${ri}].from`)}
              aria-label={`관계 ${ri} from`}
              className="h-8 w-full rounded-lg border px-2 text-sm"
              value={rel.from}
              onChange={(e) => form.setValue(`relationships.${ri}.from`, e.target.value, { shouldDirty: true })}
            >
              {names.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
            <span aria-hidden="true" className="text-sm text-muted-foreground">
              →
            </span>
            <select
              id={fieldId(`relationships[${ri}].to`)}
              aria-label={`관계 ${ri} to`}
              className="h-8 w-full rounded-lg border px-2 text-sm"
              value={rel.to}
              onChange={(e) => form.setValue(`relationships.${ri}.to`, e.target.value, { shouldDirty: true })}
            >
              {names.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-[minmax(0,1fr)_5.5rem_max-content_max-content] gap-x-2 gap-y-2">
          {rel.properties.length > 0 ? (
            <div className="col-span-4 grid grid-cols-subgrid items-center text-xs text-muted-foreground">
              <span>이름</span>
              <span>타입</span>
              <span>필수</span>
              <span className="sr-only">삭제</span>
            </div>
          ) : null}
          {rel.properties.map((prop, pi) => (
            <div
              key={pi}
              role="group"
              aria-label={`관계 ${ri} 속성 ${pi}`}
              className="col-span-4 grid grid-cols-subgrid items-center"
            >
              <Input
                id={fieldId(`relationships[${ri}].properties[${pi}].name`)}
                aria-label={`관계 ${ri} 속성 ${pi} 이름`}
                aria-invalid={fieldInvalid(issues, `relationships[${ri}].properties[${pi}].name`)}
                aria-describedby={
                  fieldInvalid(issues, `relationships[${ri}].properties[${pi}].name`)
                    ? fieldErrorId(`relationships[${ri}].properties[${pi}].name`)
                    : undefined
                }
                {...form.register(`relationships.${ri}.properties.${pi}.name`)}
              />
              <select
                aria-label={`관계 ${ri} 속성 ${pi} 타입`}
                className="h-8 w-full rounded-lg border px-2 text-sm"
                value={prop.type}
                onChange={(e) =>
                  form.setValue(
                    `relationships.${ri}.properties.${pi}.type`,
                    e.target.value as Ontology["relationships"][number]["properties"][number]["type"],
                    { shouldDirty: true },
                  )
                }
              >
                {PROPERTY_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
              <Checkbox
                checked={prop.required}
                onCheckedChange={(required) =>
                  form.setValue(`relationships.${ri}.properties.${pi}.required`, Boolean(required), { shouldDirty: true })
                }
                aria-label={`관계 ${ri} 속성 ${pi} required`}
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-label={`관계 속성 삭제 ${ri} ${pi}`}
                onClick={() =>
                  form.setValue(
                    `relationships.${ri}.properties`,
                    rel.properties.filter((_, i) => i !== pi),
                    { shouldDirty: true },
                  )
                }
              >
                삭제
              </Button>
            </div>
          ))}
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            aria-label={`관계 속성 추가 ${ri}`}
            onClick={() =>
              form.setValue(
                `relationships.${ri}.properties`,
                [...rel.properties, { name: "prop", type: "string", required: false }],
                { shouldDirty: true },
              )
            }
          >
            관계 속성 추가
          </Button>
        </div>
      ))}
    </section>
  )
}
