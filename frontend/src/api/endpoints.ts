import { api, apiText, withIfMatch } from "@/api/client"
import type {
  CreateStoreBody,
  IngestSpec,
  MappingDoc,
  MappingSaveResponse,
  OntologyDoc,
  Store,
  StoreConnectionBody,
  StoreSchema,
  Tenant,
  ValidateResponse,
} from "@/api/types"
import type { Mapping } from "@/schemas/mapping"
import type { Ontology } from "@/schemas/ontology"

export const endpoints = {
  listTenants: () => api<{ items: Tenant[] }>("/api/tenants"),
  createTenant: (body: { id: string; name: string }) =>
    api<Tenant>("/api/tenants", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    }),
  getTenant: (tid: string) => api<Tenant>(`/api/tenants/${tid}`),
  updateTenant: (tid: string, name: string) =>
    api<Tenant>(`/api/tenants/${tid}`, {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ name }),
    }),
  deleteTenant: (tid: string) => api(`/api/tenants/${tid}`, { method: "DELETE" }),
  getOntology: (tid: string) => api<OntologyDoc>(`/api/tenants/${tid}/ontology`),
  putOntology: (tid: string, doc: Ontology, revision: number) =>
    api<OntologyDoc>(`/api/tenants/${tid}/ontology`, {
      method: "PUT",
      headers: { "content-type": "application/json", ...withIfMatch(revision) },
      body: JSON.stringify(doc),
    }),
  getOntologyYaml: (tid: string) => apiText(`/api/tenants/${tid}/ontology.yaml`),
  putOntologyYaml: (tid: string, yaml: string, revision: number) =>
    api<OntologyDoc>(`/api/tenants/${tid}/ontology.yaml`, {
      method: "PUT",
      headers: { ...withIfMatch(revision) },
      body: yaml,
    }),
  validate: (tid: string, body?: { ontology?: Ontology; mappings?: { store_id: string; mapping: Mapping }[] }) =>
    api<ValidateResponse>(`/api/tenants/${tid}/validate`, {
      method: "POST",
      headers: body ? { "content-type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    }),
  listStores: (tid: string) => api<{ items: Store[] }>(`/api/tenants/${tid}/stores`),
  createStore: (tid: string, body: CreateStoreBody) =>
    api<Store>(`/api/tenants/${tid}/stores`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    }),
  getStore: (tid: string, sid: string) => api<Store>(`/api/tenants/${tid}/stores/${sid}`),
  repinStore: (tid: string, sid: string, ontology_version: string) =>
    api<Store>(`/api/tenants/${tid}/stores/${sid}`, {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ ontology_version }),
    }),
  updateStoreConnection: (tid: string, sid: string, body: StoreConnectionBody, revision: number) =>
    api<Store>(`/api/tenants/${tid}/stores/${sid}/connection`, {
      method: "PUT",
      headers: { "content-type": "application/json", ...withIfMatch(revision) },
      body: JSON.stringify(body),
    }),
  deleteStore: (tid: string, sid: string) => api(`/api/tenants/${tid}/stores/${sid}`, { method: "DELETE" }),
  introspect: (tid: string, sid: string) =>
    api<StoreSchema>(`/api/tenants/${tid}/stores/${sid}/introspect`, { method: "POST" }),
  getSchema: (tid: string, sid: string) => api<StoreSchema>(`/api/tenants/${tid}/stores/${sid}/schema`),
  getMapping: (tid: string, sid: string) => api<MappingDoc>(`/api/tenants/${tid}/stores/${sid}/mapping`),
  putMapping: (tid: string, sid: string, mapping: Mapping, revision?: number) =>
    api<MappingSaveResponse>(`/api/tenants/${tid}/stores/${sid}/mapping`, {
      method: "PUT",
      headers: { "content-type": "application/json", ...withIfMatch(revision) },
      body: JSON.stringify(mapping),
    }),
  deleteMapping: (tid: string, sid: string) =>
    api(`/api/tenants/${tid}/stores/${sid}/mapping`, { method: "DELETE" }),
  getIngestSpec: (tid: string, sid: string) => api<IngestSpec>(`/api/tenants/${tid}/stores/${sid}/ingest-spec`),
}
