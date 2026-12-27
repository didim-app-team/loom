import type { Mapping } from "@/schemas/mapping"
import type { Ontology } from "@/schemas/ontology"
import type { Issue } from "@/api/client"

export type Tenant = {
  id: string
  name: string
  ontology_version: string
  revision: number
}

export type Store = {
  id: string
  tenant_id: string
  kind: string
  ontology_version: string
  dsn_env?: string
  revision: number
}

export type OntologyDoc = Ontology & { revision: number }
export type MappingDoc = Mapping & { revision: number }

export type SchemaProp = { name: string; types: string[] }
export type SchemaLabel = { name: string; properties: SchemaProp[]; key_candidates: string[] }
export type SchemaRel = {
  name: string
  from_labels: string[]
  to_labels: string[]
  properties: SchemaProp[]
}
export type StoreSchema = {
  store_id: string
  captured_at: string
  labels: SchemaLabel[]
  relationship_types: SchemaRel[]
}

export type ValidateResponse = { ok: boolean; issues: Issue[] }

export type MappingSaveResponse = MappingDoc & { issues: Issue[]; store: Store }

export type IngestSpec = Record<string, unknown>
