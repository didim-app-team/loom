import type { Mapping } from "@/schemas/mapping"

export function mergeDraftMappings(
  stored: { store_id: string; mapping: Mapping }[],
  storeId: string,
  draft: Mapping,
) {
  return [...stored.filter((item) => item.store_id !== storeId), { store_id: storeId, mapping: draft }]
}

export function snapshotWarnings(
  mapping: Mapping,
  schema?: { labels: { name: string; properties: { name: string }[] }[]; relationship_types: { name: string }[] },
) {
  if (!schema) return mapping.entities.map((_, i) => `entities[${i}].store_label`)
  const warnings: string[] = []
  mapping.entities.forEach((em, i) => {
    const label = schema.labels.find((l) => l.name === em.store_label)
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
    if (!schema.relationship_types.some((r) => r.name === rm.store_type)) {
      warnings.push(`relationships[${i}].store_type`)
    }
  })
  return warnings
}
