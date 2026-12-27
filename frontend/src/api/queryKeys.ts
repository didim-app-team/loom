export const queryKeys = {
  tenants: ["tenants"] as const,
  tenant: (tid: string) => ["tenant", tid] as const,
  ontology: (tid: string) => ["ontology", tid] as const,
  stores: (tid: string) => ["stores", tid] as const,
  store: (tid: string, sid: string) => ["store", tid, sid] as const,
  schema: (tid: string, sid: string) => ["schema", tid, sid] as const,
  mapping: (tid: string, sid: string) => ["mapping", tid, sid] as const,
  ingestSpec: (tid: string, sid: string) => ["ingestSpec", tid, sid] as const,
}
