import type { Issue } from "@/api/client"
import type { Mapping, MappingDraft } from "@/schemas/mapping"

type OntologyTypes = {
  ontology_version: string
  entities: { name: string }[]
  relationships: { name: string }[]
}

export function alignMapping(ontology: OntologyTypes, mapping: Mapping | MappingDraft): MappingDraft {
  return {
    store_id: mapping.store_id,
    ontology_version: ontology.ontology_version,
    entities: ontology.entities.map((entity) => {
      const found = mapping.entities.find((item) => item.name === entity.name)
      return found ?? { name: entity.name, store_label: "", property_map: {} }
    }),
    relationships: ontology.relationships.map((relationship) => {
      const found = mapping.relationships.find((item) => item.name === relationship.name)
      return found ?? { name: relationship.name, store_type: "", property_map: {} }
    }),
    vector: mapping.vector,
  }
}

export function stripUnmapped(mapping: MappingDraft): MappingDraft {
  return {
    ...mapping,
    entities: mapping.entities
      .filter((entity) => entity.store_label.trim())
      .map((entity) => ({ ...entity, store_label: entity.store_label.trim() })),
    relationships: mapping.relationships
      .filter((relationship) => relationship.store_type.trim())
      .map((relationship) => ({ ...relationship, store_type: relationship.store_type.trim() })),
  }
}

export function remapMappingIssues(issues: Issue[], draft: MappingDraft, saved: MappingDraft): Issue[] {
  return issues.map((issue) => {
    const match = issue.path.match(/^(entities|relationships)\[(\d+)\](.*)$/)
    if (!match) return issue
    const kind = match[1] as "entities" | "relationships"
    const name = saved[kind][Number(match[2])]?.name
    const index = draft[kind].findIndex((item) => item.name === name)
    if (!name || index < 0) return issue
    return { ...issue, path: `${kind}[${index}]${match[3]}` }
  })
}

export function mergeDraftMappings(
  stored: { store_id: string; mapping: Mapping | MappingDraft }[],
  storeId: string,
  draft: Mapping | MappingDraft,
) {
  return [...stored.filter((item) => item.store_id !== storeId), { store_id: storeId, mapping: draft }]
}

export function snapshotWarnings(
  mapping: Mapping | MappingDraft,
  schema?: { labels: { name: string; properties: { name: string }[] }[]; relationship_types: { name: string }[] },
  qdrant = false,
) {
  if (!schema) return mapping.entities.flatMap((em, i) => (em.store_label.trim() ? [`entities[${i}].store_label`] : []))
  const warnings: string[] = []
  mapping.entities.forEach((em, i) => {
    if (!em.store_label.trim()) return
    const label =
      schema.labels.find((l) => l.name === em.store_label) ??
      (qdrant && schema.labels.length > 0 ? { properties: schema.labels.flatMap((l) => l.properties) } : undefined)
    if (!label) warnings.push(`entities[${i}].store_label`)
    else {
      for (const [domain, storeProp] of Object.entries(em.property_map)) {
        if (storeProp && !label.properties.some((p) => p.name === storeProp)) {
          warnings.push(`entities[${i}].property_map.${domain}`)
        }
      }
    }
  })
  mapping.relationships.forEach((rm, i) => {
    if (!rm.store_type.trim()) return
    if (!schema.relationship_types.some((r) => r.name === rm.store_type)) {
      warnings.push(`relationships[${i}].store_type`)
    }
  })
  return warnings
}
