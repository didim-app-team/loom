import { useRef } from "react"
import type { UseFormReturn } from "react-hook-form"
import { PROPERTY_TYPES, type Ontology } from "@/schemas/ontology"
import type { Issue } from "@/api/client"
import { fieldErrorId, fieldId } from "@/lib/issuePath"
import { fieldInvalid } from "@/lib/fieldInvalid"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"

const emptyEntity = {
  name: "Person",
  id_keys: ["ext_id"],
  properties: [
    { name: "ext_id", type: "string" as const, required: true },
    { name: "name", type: "string" as const, required: false },
  ],
}

export function EntityEditor({
  form,
  issues,
  entityIndex,
}: {
  form: UseFormReturn<Ontology>
  issues: Issue[]
  entityIndex?: number
}) {
  const entities = form.watch("entities")
  const relationships = form.watch("relationships")
  const visible = entityIndex === undefined ? entities.map((entity, ei) => ({ entity, ei })) : entities[entityIndex] ? [{ entity: entities[entityIndex], ei: entityIndex }] : []
  const lastNames = useRef<string[]>([])
  const lastPropNames = useRef<Record<string, string>>({})

  function setIdKey(ei: number, pi: number, checked: boolean) {
    const entity = form.getValues(`entities.${ei}`)
    const key = entity.properties[pi]?.name
    if (!key) return
    const id_keys = checked ? [...new Set([...entity.id_keys, key])] : entity.id_keys.filter((k) => k !== key)
    const properties = entity.properties.map((p, i) => (i === pi && checked ? { ...p, required: true } : p))
    form.setValue(`entities.${ei}.properties`, properties, { shouldDirty: true })
    form.setValue(`entities.${ei}.id_keys`, id_keys, { shouldDirty: true, shouldValidate: true })
  }

  return (
    <section className="space-y-3">
      {entityIndex === undefined ? (
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-medium">엔티티</h2>
          <Button
            type="button"
            variant="outline"
            onClick={() => form.setValue("entities", [...entities, emptyEntity], { shouldDirty: true })}
          >
            엔티티 추가
          </Button>
        </div>
      ) : null}
      {visible.map(({ entity, ei }) => {
        const referenced = relationships.some((rel) => rel.from === entity.name || rel.to === entity.name)
        const idKeysError =
          form.formState.errors.entities?.[ei]?.id_keys?.message ??
          issues.find((issue) => issue.path === `entities[${ei}].id_keys`)?.message
        return (
          <div key={ei} className="space-y-2 rounded-lg border p-4">
            <div className="flex gap-2">
              <Input
                id={fieldId(`entities[${ei}].name`)}
                aria-label={`엔티티 ${ei} 이름`}
                aria-invalid={fieldInvalid(issues, `entities[${ei}].name`) || Boolean(form.formState.errors.entities?.[ei]?.name)}
                aria-describedby={
                  fieldInvalid(issues, `entities[${ei}].name`) || form.formState.errors.entities?.[ei]?.name
                    ? fieldErrorId(`entities[${ei}].name`)
                    : undefined
                }
                {...form.register(`entities.${ei}.name`)}
                onFocus={(event) => {
                  if (event.target.value) lastNames.current[ei] = event.target.value
                }}
                onChange={(event) => {
                  void form.register(`entities.${ei}.name`).onChange(event)
                  const next = event.target.value
                  const prev = lastNames.current[ei]
                  if (!next || !prev || prev === next) return
                  lastNames.current[ei] = next
                  form.setValue(
                    "relationships",
                    form.getValues("relationships").map((rel) => ({
                      ...rel,
                      from: rel.from === prev ? next : rel.from,
                      to: rel.to === prev ? next : rel.to,
                    })),
                    { shouldDirty: true },
                  )
                }}
              />
              <Button
                type="button"
                variant="ghost"
                onClick={() => {
                  if (referenced && !window.confirm("이 엔티티를 참조하는 관계가 있습니다. 삭제할까요?")) return
                  form.setValue(
                    "entities",
                    entities.filter((_, i) => i !== ei),
                    { shouldDirty: true },
                  )
                }}
              >
                삭제
              </Button>
            </div>
            {form.formState.errors.entities?.[ei]?.name || fieldInvalid(issues, `entities[${ei}].name`) ? (
              <p id={fieldErrorId(`entities[${ei}].name`)} className="text-sm text-destructive">
                {form.formState.errors.entities?.[ei]?.name?.message ??
                  issues.find((issue) => issue.path === `entities[${ei}].name`)?.message}
              </p>
            ) : null}
            <div className="grid grid-cols-[minmax(0,1fr)_5.5rem_max-content_max-content_max-content] gap-x-2 gap-y-2">
            {entity.properties.length > 0 ? (
              <div className="col-span-5 grid grid-cols-subgrid items-center text-xs text-muted-foreground">
                <span>이름</span>
                <span>타입</span>
                <span>필수</span>
                <span>키</span>
                <span className="sr-only">삭제</span>
              </div>
            ) : null}
            {entity.properties.map((prop, pi) => (
              <div
                key={pi}
                role="group"
                aria-label={`${entity.name} 속성 ${pi}`}
                className="col-span-5 grid grid-cols-subgrid items-center"
              >
                <Input
                  id={fieldId(`entities[${ei}].properties[${pi}].name`)}
                  aria-label={`${entity.name} 속성 ${pi} 이름`}
                  aria-invalid={fieldInvalid(issues, `entities[${ei}].properties[${pi}].name`)}
                  aria-describedby={
                    fieldInvalid(issues, `entities[${ei}].properties[${pi}].name`)
                      ? fieldErrorId(`entities[${ei}].properties[${pi}].name`)
                      : undefined
                  }
                  {...form.register(`entities.${ei}.properties.${pi}.name`)}
                  onFocus={(event) => {
                    lastPropNames.current[`${ei}:${pi}`] = event.target.value
                  }}
                  onChange={(event) => {
                    const slot = `${ei}:${pi}`
                    const prev = lastPropNames.current[slot] ?? form.getValues(`entities.${ei}.properties.${pi}.name`)
                    void form.register(`entities.${ei}.properties.${pi}.name`).onChange(event)
                    const next = event.target.value
                    lastPropNames.current[slot] = next
                    if (prev === next) return
                    const id_keys = form.getValues(`entities.${ei}.id_keys`)
                    if (!id_keys.includes(prev)) return
                    form.setValue(
                      `entities.${ei}.id_keys`,
                      id_keys.map((key) => (key === prev ? next : key)),
                      { shouldDirty: true, shouldValidate: true },
                    )
                  }}
                />
                <select
                  aria-label={`${entity.name} 속성 ${pi} 타입`}
                  className="h-8 w-full rounded-lg border px-2 text-sm"
                  value={prop.type}
                  onChange={(e) =>
                    form.setValue(
                      `entities.${ei}.properties.${pi}.type`,
                      e.target.value as Ontology["entities"][number]["properties"][number]["type"],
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
                  disabled={entity.id_keys.includes(prop.name)}
                  onCheckedChange={(required) =>
                    form.setValue(`entities.${ei}.properties.${pi}.required`, Boolean(required), { shouldDirty: true })
                  }
                  aria-label={`${entity.name} 속성 ${pi} required`}
                />
                <Checkbox
                  id={pi === 0 ? fieldId(`entities[${ei}].id_keys`) : undefined}
                  checked={entity.id_keys.includes(prop.name)}
                  onCheckedChange={(checked) => setIdKey(ei, pi, Boolean(checked))}
                  aria-label={`${entity.name} 속성 ${pi} 키`}
                  aria-invalid={pi === 0 && idKeysError ? true : undefined}
                  aria-describedby={pi === 0 && idKeysError ? fieldErrorId(`entities[${ei}].id_keys`) : undefined}
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  aria-label={`속성 삭제 ${entity.name} ${pi}`}
                  onClick={() => {
                    const removed = entity.properties[pi]?.name
                    form.setValue(
                      `entities.${ei}.properties`,
                      entity.properties.filter((_, i) => i !== pi),
                      { shouldDirty: true, shouldValidate: true },
                    )
                    if (removed && entity.id_keys.includes(removed)) {
                      form.setValue(
                        `entities.${ei}.id_keys`,
                        entity.id_keys.filter((key) => key !== removed),
                        { shouldDirty: true, shouldValidate: true },
                      )
                    }
                  }}
                >
                  삭제
                </Button>
              </div>
            ))}
            </div>
            {idKeysError ? (
              <p id={fieldErrorId(`entities[${ei}].id_keys`)} className="text-sm text-destructive">
                {String(idKeysError)}
              </p>
            ) : null}
            <Button
              type="button"
              variant="outline"
              size="sm"
              aria-label={`속성 추가 ${entity.name}`}
              onClick={() =>
                form.setValue(
                  `entities.${ei}.properties`,
                  [...entity.properties, { name: "prop", type: "string", required: false }],
                  { shouldDirty: true },
                )
              }
            >
              속성 추가
            </Button>
          </div>
        )
      })}
    </section>
  )
}
