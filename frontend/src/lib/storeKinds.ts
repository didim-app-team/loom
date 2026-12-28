export const LIVE_STORE_KINDS = [
  { value: "neo4j", label: "Neo4j" },
  { value: "memgraph", label: "Memgraph" },
  { value: "puppygraph", label: "PuppyGraph" },
  { value: "hydradb", label: "HydraDB" },
] as const

export const STORE_KINDS = [...LIVE_STORE_KINDS, { value: "memory", label: "memory" }] as const

export type StoreKind = (typeof STORE_KINDS)[number]["value"]

export function isLiveStoreKind(kind: string): boolean {
  return LIVE_STORE_KINDS.some((item) => item.value === kind)
}
