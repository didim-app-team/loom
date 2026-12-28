import { z } from "zod"
import { entityName, relationshipName } from "./ontology"

const vectorMapping = z.object({ type_field: z.string().optional(), vector_name: z.string().optional() }).optional()

export const mappingSchema = z.object({
  store_id: z.string(),
  ontology_version: z.string(),
  entities: z.array(
    z.object({
      name: entityName,
      store_label: z.string().min(1),
      property_map: z.record(z.string(), z.string()),
    }),
  ),
  relationships: z.array(
    z.object({
      name: relationshipName,
      store_type: z.string().min(1),
      property_map: z.record(z.string(), z.string()),
    }),
  ),
  vector: vectorMapping,
})

export const mappingDraftSchema = z.object({
  store_id: z.string(),
  ontology_version: z.string(),
  entities: z.array(
    z.object({
      name: entityName,
      store_label: z.string(),
      property_map: z.record(z.string(), z.string()),
    }),
  ),
  relationships: z.array(
    z.object({
      name: relationshipName,
      store_type: z.string(),
      property_map: z.record(z.string(), z.string()),
    }),
  ),
  vector: vectorMapping,
})

export type Mapping = z.infer<typeof mappingSchema>
export type MappingDraft = z.infer<typeof mappingDraftSchema>

export function missingIdKeys(idKeys: string[], propertyMap: Record<string, string>): string[] {
  return idKeys.filter((key) => !propertyMap[key])
}
