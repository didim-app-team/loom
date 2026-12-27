import { z } from "zod"

export const PROPERTY_TYPES = ["string", "int", "float", "bool", "date", "datetime"] as const

export const entityName = z.string().regex(/^[A-Z][A-Za-z0-9_]*$/, "엔티티 이름 규칙")
export const relationshipName = z.string().regex(/^[A-Z][A-Z0-9_]*$/, "관계 이름 규칙")
export const propertyName = z.string().regex(/^[a-z][a-z0-9_]*$/, "속성 이름 규칙")
export const tenantId = z.string().regex(/^[a-z][a-z0-9_]*$/, "테넌트 id 규칙")

export const propertySchema = z.object({
  name: propertyName,
  type: z.enum(PROPERTY_TYPES),
  required: z.boolean(),
})

export const entitySchema = z
  .object({
    name: entityName,
    id_keys: z.array(propertyName).min(1, "id_keys 필요"),
    properties: z.array(propertySchema),
  })
  .superRefine((entity, ctx) => {
    for (const key of entity.id_keys) {
      const prop = entity.properties.find((p) => p.name === key)
      if (!prop) {
        ctx.addIssue({ code: "custom", message: `id_keys ${key}는 속성에 있어야 합니다`, path: ["id_keys"] })
      } else if (!prop.required) {
        ctx.addIssue({ code: "custom", message: `id_keys ${key}는 required여야 합니다`, path: ["id_keys"] })
      }
    }
  })

export const relationshipSchema = z.object({
  name: relationshipName,
  from: entityName,
  to: entityName,
  properties: z.array(propertySchema),
})

export const ontologySchema = z.object({
  ontology_version: z.string().min(1),
  entities: z.array(entitySchema),
  relationships: z.array(relationshipSchema),
})

export type Ontology = z.infer<typeof ontologySchema>
export type EntityType = z.infer<typeof entitySchema>
export type RelationshipType = z.infer<typeof relationshipSchema>
export type PropertyDef = z.infer<typeof propertySchema>

export function ontologyBodyChanged(a: Ontology, b: Ontology): boolean {
  return (
    JSON.stringify({ entities: a.entities, relationships: a.relationships }) !==
    JSON.stringify({ entities: b.entities, relationships: b.relationships })
  )
}
