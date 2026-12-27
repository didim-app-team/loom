import type { Mapping } from "@/schemas/mapping"
import type { Ontology } from "@/schemas/ontology"
import type { Issue } from "@/api/client"
import type { MappingDoc, OntologyDoc, Store, StoreSchema, Tenant } from "@/api/types"

export type MockDb = {
  tenants: Tenant[]
  ontologies: Record<string, OntologyDoc>
  stores: Store[]
  schemas: Record<string, StoreSchema>
  mappings: Record<string, MappingDoc>
  validateIssues: Issue[] | null
  deleteTenantError: string | null
  nextOntologyPut: "ok" | "412" | null
  nextMappingPut: "ok" | "412" | null
  yamlPutIssues: Issue[] | null
  ontologyPutIssues: Issue[] | null
}

export const db: MockDb = emptyDb()

export function emptyDb(): MockDb {
  return {
    tenants: [],
    ontologies: {},
    stores: [],
    schemas: {},
    mappings: {},
    validateIssues: null,
    deleteTenantError: null,
    nextOntologyPut: null,
    nextMappingPut: null,
    yamlPutIssues: null,
    ontologyPutIssues: null,
  }
}

export function resetDb() {
  Object.assign(db, emptyDb())
}

export function schemaKey(tid: string, sid: string) {
  return `${tid}/${sid}`
}

export function seedTenant(partial?: Partial<Tenant> & { ontology?: Ontology }) {
  const tenant: Tenant = {
    id: partial?.id ?? "acme",
    name: partial?.name ?? "Acme",
    ontology_version: partial?.ontology_version ?? "0.1.0",
    revision: partial?.revision ?? 1,
  }
  db.tenants.push(tenant)
  const ontology = partial?.ontology ?? {
    ontology_version: tenant.ontology_version,
    entities: [],
    relationships: [],
  }
  db.ontologies[tenant.id] = { ...ontology, ontology_version: tenant.ontology_version, revision: 1 }
  return tenant
}

export function seedStore(tid: string, partial?: Partial<Store>) {
  const store: Store = {
    id: partial?.id ?? "mem",
    tenant_id: tid,
    kind: "memory",
    ontology_version: partial?.ontology_version ?? db.tenants.find((t) => t.id === tid)?.ontology_version ?? "0.1.0",
    revision: partial?.revision ?? 1,
  }
  db.stores.push(store)
  return store
}

export function personOntology(version = "0.1.0"): Ontology {
  return {
    ontology_version: version,
    entities: [
      {
        name: "Person",
        id_keys: ["ext_id"],
        properties: [
          { name: "ext_id", type: "string", required: true },
          { name: "name", type: "string", required: false },
        ],
      },
      {
        name: "Organization",
        id_keys: ["ext_id"],
        properties: [{ name: "ext_id", type: "string", required: true }],
      },
    ],
    relationships: [
      {
        name: "WORKS_AT",
        from: "Person",
        to: "Organization",
        properties: [{ name: "role", type: "string", required: false }],
      },
    ],
  }
}

export function seedMapping(tid: string, sid: string, mapping: Mapping, revision = 1) {
  db.mappings[schemaKey(tid, sid)] = { ...mapping, revision }
}
