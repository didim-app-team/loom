import { Link, useParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { api, ApiError } from "@/api/client"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"

type Store = { id: string; kind: string; ontology_version: string; revision: number }
type Tenant = { ontology_version: string }
type Schema = { store_id: string; captured_at: string; labels: { name: string }[] }

export function StorePage() {
  const { tenantId, storeId } = useParams()
  const qc = useQueryClient()
  const tenant = useQuery({
    queryKey: ["tenant", tenantId],
    queryFn: () => api<Tenant>(`/api/tenants/${tenantId}`),
  })
  const store = useQuery({
    queryKey: ["store", tenantId, storeId],
    queryFn: () => api<Store>(`/api/tenants/${tenantId}/stores/${storeId}`),
  })
  const schema = useQuery({
    queryKey: ["schema", tenantId, storeId],
    queryFn: () => api<Schema>(`/api/tenants/${tenantId}/stores/${storeId}/schema`),
    retry: false,
  })
  const mapping = useQuery({
    queryKey: ["mapping", tenantId, storeId],
    queryFn: () => api(`/api/tenants/${tenantId}/stores/${storeId}/mapping`),
    retry: false,
  })
  const ingest = useQuery({
    queryKey: ["ingestSpec", tenantId, storeId],
    queryFn: () => api(`/api/tenants/${tenantId}/stores/${storeId}/ingest-spec`),
    retry: false,
  })
  const introspect = useMutation({
    mutationFn: () =>
      api(`/api/tenants/${tenantId}/stores/${storeId}/introspect`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["schema", tenantId, storeId] }),
  })
  const repin = useMutation({
    mutationFn: () =>
      api(`/api/tenants/${tenantId}/stores/${storeId}`, {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ ontology_version: tenant.data?.ontology_version }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["store", tenantId, storeId] })
      qc.invalidateQueries({ queryKey: ["stores", tenantId] })
    },
  })
  const dropMapping = useMutation({
    mutationFn: () => api(`/api/tenants/${tenantId}/stores/${storeId}/mapping`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["mapping", tenantId, storeId] })
      qc.invalidateQueries({ queryKey: ["ingestSpec", tenantId, storeId] })
    },
  })

  if (!store.data) return <p>불러오는 중…</p>
  const pinMismatch = tenant.data && store.data.ontology_version !== tenant.data.ontology_version

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">{store.data.id}</h1>
      <p className="text-sm text-muted-foreground">
        {store.data.kind} · 핀 {store.data.ontology_version}
      </p>
      {pinMismatch ? <Badge variant="destructive">핀 불일치. 매핑을 다시 저장하세요.</Badge> : null}
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => introspect.mutate()}>introspect</Button>
        <Button variant="outline" render={<Link to={`/t/${tenantId}/stores/${storeId}/mapping`} />}>
          매핑
        </Button>
        {!mapping.data ? (
          <Button variant="outline" onClick={() => repin.mutate()}>
            재핀
          </Button>
        ) : (
          <Button variant="outline" onClick={() => dropMapping.mutate()}>
            매핑 삭제
          </Button>
        )}
      </div>
      {schema.data ? (
        <p>스냅샷 {schema.data.captured_at} · 라벨 {schema.data.labels.map((l) => l.name).join(", ") || "없음"}</p>
      ) : (
        <p className="text-muted-foreground">스키마가 없습니다. introspect를 실행하세요.</p>
      )}
      {ingest.data ? (
        <pre className="overflow-auto rounded-lg border p-3 text-xs">{JSON.stringify(ingest.data, null, 2)}</pre>
      ) : ingest.error instanceof ApiError ? (
        <p className="text-sm text-destructive">{ingest.error.message}</p>
      ) : null}
    </div>
  )
}
