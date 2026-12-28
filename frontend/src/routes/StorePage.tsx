import { useState } from "react"
import { Link, useNavigate, useParams } from "react-router-dom"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { endpoints } from "@/api/endpoints"
import { queryKeys } from "@/api/queryKeys"
import { useIngestSpec, useMapping, useOntology, useSchema, useStore, useTenant } from "@/api/queries"
import { ApiError } from "@/api/client"
import { AsyncState } from "@/components/common/AsyncState"
import { ConfirmDialog } from "@/components/common/ConfirmDialog"
import { PageHeader } from "@/components/common/PageHeader"
import { IngestSpecViewer, type IngestBlock } from "@/components/store/IngestSpecViewer"
import { SchemaExplorer } from "@/components/store/SchemaExplorer"
import { EditConnectionDialog } from "@/components/store/EditConnectionDialog"
import type { StoreConnectionBody } from "@/api/types"
import { isVectorStoreKind, storeConnection } from "@/lib/storeKinds"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"

function missingRequired(
  ontology: { entities: { name: string; properties: { name: string; required: boolean }[] }[] } | undefined,
  mapping: { entities: { name: string; property_map: Record<string, string> }[] } | undefined,
) {
  const missing: string[] = []
  for (const entity of ontology?.entities ?? []) {
    const mapped = mapping?.entities.find((e) => e.name === entity.name)
    for (const prop of entity.properties.filter((p) => p.required)) {
      if (!mapped?.property_map[prop.name]) missing.push(`${entity.name}.${prop.name}`)
    }
  }
  return missing
}

export function StorePage() {
  const { tenantId = "", storeId = "" } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const tenant = useTenant(tenantId)
  const store = useStore(tenantId, storeId)
  const schema = useSchema(tenantId, storeId)
  const mapping = useMapping(tenantId, storeId)
  const ontology = useOntology(tenantId)
  const ingest = useIngestSpec(tenantId, storeId)
  const [dropMapping, setDropMapping] = useState(false)
  const [dropStore, setDropStore] = useState(false)
  const [editConnection, setEditConnection] = useState(false)
  const [checkMapping, setCheckMapping] = useState(false)

  const updateConnection = useMutation({
    mutationFn: (body: StoreConnectionBody) => endpoints.updateStoreConnection(tenantId, storeId, body, store.data!.revision),
    onSuccess: (next) => {
      const prev = store.data
      const moved =
        prev?.connection?.url !== next.connection?.url ||
        prev?.connection?.user !== next.connection?.user ||
        prev?.namespace !== next.namespace
      setCheckMapping(moved && Boolean(mapping.data))
      setEditConnection(false)
      qc.setQueryData(queryKeys.store(tenantId, storeId), next)
      void qc.invalidateQueries({ queryKey: queryKeys.stores(tenantId) })
      void qc.invalidateQueries({ queryKey: queryKeys.schema(tenantId, storeId) })
      void qc.invalidateQueries({ queryKey: queryKeys.ingestSpec(tenantId, storeId) })
    },
  })

  const introspect = useMutation({
    mutationFn: () => endpoints.introspect(tenantId, storeId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.schema(tenantId, storeId) })
    },
  })
  const repin = useMutation({
    mutationFn: () => endpoints.repinStore(tenantId, storeId, tenant.data?.ontology_version ?? ""),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.store(tenantId, storeId) })
      void qc.invalidateQueries({ queryKey: queryKeys.stores(tenantId) })
    },
  })
  const deleteMapping = useMutation({
    mutationFn: () => endpoints.deleteMapping(tenantId, storeId),
    onSuccess: () => {
      setDropMapping(false)
      void qc.invalidateQueries({ queryKey: queryKeys.mapping(tenantId, storeId) })
      void qc.invalidateQueries({ queryKey: queryKeys.ingestSpec(tenantId, storeId) })
    },
  })
  const deleteStore = useMutation({
    mutationFn: () => endpoints.deleteStore(tenantId, storeId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.stores(tenantId) })
      navigate(`/t/${tenantId}/stores`)
    },
  })

  const spec = store.data ? storeConnection(store.data.kind) : undefined
  const schemaMissing = schema.error instanceof ApiError && schema.error.status === 404
  const mappingMissing = mapping.error instanceof ApiError && mapping.error.status === 404
  const pinMismatch = Boolean(tenant.data && store.data && store.data.ontology_version !== tenant.data.ontology_version)
  const ingestFailed = ingest.error instanceof ApiError && ingest.error.status === 409
  let block: IngestBlock | null = ingest.data ? { kind: "ok", spec: ingest.data } : null
  if (ingestFailed) {
    if (mappingMissing) block = { kind: "no_mapping" }
    else if (pinMismatch) block = { kind: "pin_mismatch" }
    else block = { kind: "required_unmapped", missing: missingRequired(ontology.data, mapping.data) }
  }

  return (
    <AsyncState
      loading={store.isLoading}
      error={store.error instanceof Error ? store.error.message : null}
      onRetry={() => void store.refetch()}
    >
      {store.data ? (
        <div className="space-y-6">
          <PageHeader
            title={store.data.id}
            description={`${store.data.kind} · 핀 ${store.data.ontology_version}`}
            actions={
              <>
                <Button type="button" onClick={() => introspect.mutate()} disabled={introspect.isPending}>
                  introspect
                </Button>
                <Button variant="outline" nativeButton={false} render={<Link to={`/t/${tenantId}/stores/${storeId}/mapping`} />}>
                  매핑 편집
                </Button>
                {mappingMissing ? (
                  <Button type="button" variant="outline" onClick={() => repin.mutate()} disabled={repin.isPending}>
                    재핀
                  </Button>
                ) : mapping.data ? (
                  <Button type="button" variant="outline" onClick={() => setDropMapping(true)}>
                    매핑 삭제
                  </Button>
                ) : null}
                <Button type="button" variant="destructive" onClick={() => setDropStore(true)}>
                  스토어 삭제
                </Button>
              </>
            }
          />
          {pinMismatch ? (
            <Alert variant="destructive">
              <AlertDescription>핀 불일치. 매핑을 다시 저장하세요.</AlertDescription>
            </Alert>
          ) : null}
          {introspect.isPending ? <p>introspect 실행 중…</p> : null}
          {introspect.error instanceof ApiError ? <p className="text-sm text-destructive">{introspect.error.message}</p> : null}
          {spec ? (
            <section aria-label="접속 정보" className="space-y-2 rounded-lg border p-3 text-sm">
              <div className="flex items-center justify-between gap-2">
                <h2 className="font-medium">접속 정보</h2>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    updateConnection.reset()
                    setEditConnection(true)
                  }}
                >
                  접속 수정
                </Button>
              </div>
              {store.data.connection ? (
                <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1">
                  <dt className="text-muted-foreground">접속 주소</dt>
                  <dd className="break-all">{store.data.connection.url}</dd>
                  {spec.user ? (
                    <>
                      <dt className="text-muted-foreground">{spec.user.label}</dt>
                      <dd className="break-all">{store.data.connection.user ?? "없음"}</dd>
                    </>
                  ) : null}
                  <dt className="text-muted-foreground">{spec.secret.label}</dt>
                  <dd>{store.data.connection.secret_set ? "설정됨" : "없음"}</dd>
                  <dt className="text-muted-foreground">{spec.namespace.label}</dt>
                  <dd className="break-all">{store.data.namespace ?? "DB 기본값"}</dd>
                  {isVectorStoreKind(store.data.kind) ? (
                    <>
                      <dt className="text-muted-foreground">임베딩 주소</dt>
                      <dd className="break-all">{store.data.embedding?.url ?? "없음"}</dd>
                      {store.data.embedding ? (
                        <>
                          <dt className="text-muted-foreground">임베딩 모델</dt>
                          <dd className="break-all">{store.data.embedding.model}</dd>
                          <dt className="text-muted-foreground">임베딩 API 키</dt>
                          <dd>{store.data.embedding.secret_set ? "설정됨" : "없음"}</dd>
                        </>
                      ) : null}
                    </>
                  ) : null}
                </dl>
              ) : (
                <p className="text-muted-foreground">접속 정보가 없습니다.</p>
              )}
              {checkMapping ? <p className="text-muted-foreground">접속 대상이 바뀌었습니다. 매핑을 확인하세요.</p> : null}
            </section>
          ) : null}
          {spec && editConnection ? (
            <EditConnectionDialog
              store={store.data}
              spec={spec}
              pending={updateConnection.isPending}
              error={
                updateConnection.error instanceof ApiError
                  ? (updateConnection.error.body.issues?.[0]?.message ?? updateConnection.error.message)
                  : null
              }
              onClose={() => setEditConnection(false)}
              onSave={(body) => updateConnection.mutate(body)}
            />
          ) : null}
          <SchemaExplorer schema={schema.data} missing={schemaMissing} />
          <IngestSpecViewer tenantId={tenantId} storeId={storeId} block={block} />
          <ConfirmDialog
            open={dropMapping}
            title="매핑 삭제"
            description="매핑을 삭제하면 재핀할 수 있습니다."
            pending={deleteMapping.isPending}
            error={deleteMapping.error instanceof ApiError ? deleteMapping.error.message : null}
            onCancel={() => setDropMapping(false)}
            onConfirm={() => deleteMapping.mutate()}
          />
          <ConfirmDialog
            open={dropStore}
            title="스토어 삭제"
            description="스냅샷과 매핑도 함께 삭제됩니다."
            pending={deleteStore.isPending}
            error={deleteStore.error instanceof ApiError ? deleteStore.error.message : null}
            onCancel={() => setDropStore(false)}
            onConfirm={() => deleteStore.mutate()}
          />
        </div>
      ) : null}
    </AsyncState>
  )
}
