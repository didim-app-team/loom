export const LIVE_STORE_KINDS = [
  { value: "neo4j", label: "Neo4j" },
  { value: "memgraph", label: "Memgraph" },
  { value: "puppygraph", label: "PuppyGraph" },
  { value: "hydradb", label: "HydraDB" },
] as const

export const VECTOR_STORE_KINDS = [
  { value: "pgvector", label: "pgvector" },
  { value: "qdrant", label: "Qdrant" },
] as const

export const STORE_KINDS = [...LIVE_STORE_KINDS, ...VECTOR_STORE_KINDS, { value: "memory", label: "memory" }] as const

export type StoreKind = (typeof STORE_KINDS)[number]["value"]

export function isVectorStoreKind(kind: string): boolean {
  return VECTOR_STORE_KINDS.some((item) => item.value === kind)
}

type Field = { label: string; required: boolean; example?: string }

export type StoreConnectionSpec = {
  url: { example: string; schemes: string[] }
  user?: Field
  secret: Field
  namespace: Field
}

const BOLT = ["neo4j", "neo4j+s", "neo4j+ssc", "bolt", "bolt+s", "bolt+ssc"]

const STORE_CONNECTIONS: Partial<Record<StoreKind, StoreConnectionSpec>> = {
  neo4j: {
    url: { example: "neo4j://localhost:7687", schemes: BOLT },
    user: { label: "사용자명", required: true, example: "neo4j" },
    secret: { label: "비밀번호", required: true },
    namespace: { label: "데이터베이스", required: false, example: "neo4j" },
  },
  memgraph: {
    url: { example: "bolt://localhost:7687", schemes: BOLT },
    user: { label: "사용자명", required: false },
    secret: { label: "비밀번호", required: false },
    namespace: { label: "데이터베이스", required: false, example: "memgraph" },
  },
  puppygraph: {
    url: { example: "bolt://localhost:7687", schemes: BOLT },
    user: { label: "사용자명", required: true, example: "puppygraph" },
    secret: { label: "비밀번호", required: true },
    namespace: { label: "그래프", required: false, example: "my_graph" },
  },
  hydradb: {
    url: { example: "bolt://localhost:7687", schemes: BOLT },
    secret: { label: "인증 토큰", required: true },
    namespace: { label: "그래프", required: false, example: "default" },
  },
  pgvector: {
    url: { example: "postgresql://localhost:5432/postgres", schemes: ["postgres", "postgresql"] },
    user: { label: "사용자명", required: true, example: "postgres" },
    secret: { label: "비밀번호", required: false },
    namespace: { label: "스키마", required: false, example: "public" },
  },
  qdrant: {
    url: { example: "http://localhost:6333", schemes: ["http", "https"] },
    secret: { label: "API 키", required: false },
    namespace: { label: "컬렉션", required: true, example: "entities" },
  },
}

export function storeConnection(kind: string): StoreConnectionSpec | undefined {
  return STORE_CONNECTIONS[kind as StoreKind]
}
