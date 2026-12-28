import { useEffect, useMemo, useState } from "react"
import { useParams } from "react-router-dom"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useForm, useWatch } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { toast } from "sonner"
import { endpoints } from "@/api/endpoints"
import { queryKeys } from "@/api/queryKeys"
import { useMapping, useOntology, useSchema, useStore, useStores } from "@/api/queries"
import { ApiError, type Issue } from "@/api/client"
import type { MappingDoc } from "@/api/types"
import { alignMapping, mergeDraftMappings, remapMappingIssues, snapshotWarnings, stripUnmapped } from "@/lib/mappingDraft"
import { sanitizePropertyMap } from "@/lib/propertyMap"
import { isVectorStoreKind } from "@/lib/storeKinds"
import { mappingDraftSchema, missingIdKeys, type Mapping, type MappingDraft } from "@/schemas/mapping"
import { useWorkspace } from "@/stores/workspace"
import { AsyncState } from "@/components/common/AsyncState"
import { ConflictDialog } from "@/components/common/ConflictDialog"
import { IssueList } from "@/components/common/IssueList"
import { PageHeader } from "@/components/common/PageHeader"
import { UnsavedChangesGuard } from "@/components/common/UnsavedChangesGuard"
import { EntityMappingCard } from "@/components/mapping/EntityMappingCard"
import { RelationshipMappingCard } from "@/components/mapping/RelationshipMappingCard"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"

const STORE_CODES = new Set(["coverage_miss", "ontology_version_mismatch"])

function emptyMapping(storeId: string, version: string): Mapping {
  return { store_id: storeId, ontology_version: version, entities: [], relationships: [] }
}

function sanitizeVector(vector: Mapping["vector"]): Mapping["vector"] {
  const type_field = vector?.type_field?.trim() || undefined
  const vector_name = vector?.vector_name?.trim() || undefined
  return type_field || vector_name ? { type_field, vector_name } : undefined
}

function strip(doc: MappingDoc): Mapping {
  return {
    store_id: doc.store_id,
    ontology_version: doc.ontology_version,
    entities: doc.entities,
    relationships: doc.relationships,
    vector: doc.vector,
  }
}

export function MappingPage() {
  const { tenantId = "", storeId = "" } = useParams()
  const ontology = useOntology(tenantId)
  const mapping = useMapping(tenantId, storeId)
  const store = useStore(tenantId, storeId)
  const schema = useSchema(tenantId, storeId)
  const stores = useStores(tenantId)
  const mappingMissing = mapping.error instanceof ApiError && mapping.error.status === 404
  const ready = Boolean(ontology.data && store.data && (mapping.data || mappingMissing))

  return (
    <AsyncState
      loading={!ready && (ontology.isLoading || mapping.isLoading || store.isLoading)}
      error={ontology.error instanceof Error ? ontology.error.message : store.error instanceof Error ? store.error.message : null}
      onRetry={() => {
        void ontology.refetch()
        void mapping.refetch()
      }}
    >
      {ready && ontology.data && store.data ? (
        <MappingEditor
          tenantId={tenantId}
          storeId={storeId}
          ontology={ontology.data}
          initial={mapping.data ? strip(mapping.data) : emptyMapping(storeId, ontology.data.ontology_version)}
          revision={mapping.data?.revision}
          pin={store.data.ontology_version}
          vector={isVectorStoreKind(store.data.kind)}
          qdrant={store.data.kind === "qdrant"}
          schema={schema.data}
          storeIds={(stores.data?.items ?? []).map((s) => s.id)}
        />
      ) : null}
    </AsyncState>
  )
}

function MappingEditor({
  tenantId,
  storeId,
  ontology,
  initial,
  revision,
  pin,
  vector,
  qdrant,
  schema,
  storeIds,
}: {
  tenantId: string
  storeId: string
  ontology: { ontology_version: string; entities: { name: string; id_keys: string[]; properties: { name: string; required: boolean; type: string }[] }[]; relationships: { name: string; from: string; to: string; properties: { name: string; required: boolean; type: string }[] }[] }
  initial: Mapping
  revision?: number
  pin: string
  vector: boolean
  qdrant: boolean
  schema?: { labels: { name: string; properties: { name: string }[] }[]; relationship_types: { name: string; from_labels: string[]; to_labels: string[]; properties: { name: string }[] }[]; store_id: string; captured_at: string }
  storeIds: string[]
}) {
  const qc = useQueryClient()
  const setDirty = useWorkspace((s) => s.setMappingDirty)
  const form = useForm<MappingDraft>({
    resolver: zodResolver(mappingDraftSchema),
    defaultValues: alignMapping(ontology, initial),
  })
  const values = useWatch({ control: form.control }) as MappingDraft
  const [issues, setIssues] = useState<Issue[]>([])
  const [draftIssues, setDraftIssues] = useState<Issue[]>([])
  const [notice, setNotice] = useState("")
  const [clientError, setClientError] = useState("")
  const [loadedRevision, setLoadedRevision] = useState<number | undefined>(revision)
  const [serverDoc, setServerDoc] = useState<MappingDoc | null>(null)
  const [conflictOpen, setConflictOpen] = useState(false)
  const [bannerRevision, setBannerRevision] = useState<number | null>(null)
  const dirty = form.formState.isDirty
  const warnings = snapshotWarnings(values, schema, qdrant)
  const [selection, setSelection] = useState<{ kind: "entity" | "relationship"; index: number } | null>(
    ontology.entities.length > 0
      ? { kind: "entity", index: 0 }
      : !vector && ontology.relationships.length > 0
        ? { kind: "relationship", index: 0 }
        : null,
  )

  useEffect(() => {
    setDirty(dirty)
  }, [dirty, setDirty])
  useEffect(() => () => setDirty(false), [setDirty])

  function selectIssuePath(path: string) {
    const match = path.match(/^(entities|relationships)\[(\d+)\]/)
    if (!match) return
    const index = Number(match[2])
    if (match[1] === "entities" && ontology.entities[index]) setSelection({ kind: "entity", index })
    if (!vector && match[1] === "relationships" && ontology.relationships[index]) setSelection({ kind: "relationship", index })
  }

  function sanitize(doc: MappingDraft): Mapping {
    const stripped = stripUnmapped(doc)
    return {
      ...stripped,
      ontology_version: ontology.ontology_version,
      entities: stripped.entities.map((e) => {
        const props = sanitizePropertyMap(e.property_map)
        if (!vector) return { ...e, property_map: props }
        const keys = ontology.entities.find((o) => o.name === e.name)?.id_keys ?? []
        return { ...e, property_map: Object.fromEntries(Object.entries(props).filter(([k]) => keys.includes(k))) }
      }),
      relationships: vector ? [] : stripped.relationships.map((r) => ({ ...r, property_map: sanitizePropertyMap(r.property_map) })),
      vector: vector ? sanitizeVector(stripped.vector) : undefined,
    }
  }

  const save = useMutation({
    mutationFn: async ({ doc, rev }: { doc: MappingDraft; rev?: number }) => {
      const clean = sanitize(doc)
      for (const em of clean.entities) {
        const ent = ontology.entities.find((e) => e.name === em.name)
        if (ent && missingIdKeys(ent.id_keys, em.property_map).length) {
          throw new ApiError(400, {
            error: "validation_failed",
            message: `${em.name} id_keys가 property_map에 없습니다`,
          })
        }
      }
      return endpoints.putMapping(tenantId, storeId, clean, rev)
    },
    onSuccess: (saved) => {
      setIssues(remapMappingIssues(saved.issues ?? [], alignMapping(ontology, saved), strip(saved)))
      setNotice(`저장했습니다. 핀 ${saved.store.ontology_version}`)
      setBannerRevision(null)
      setConflictOpen(false)
      form.reset(alignMapping(ontology, strip(saved)))
      setLoadedRevision(saved.revision)
      void qc.invalidateQueries({ queryKey: queryKeys.mapping(tenantId, storeId) })
      void qc.invalidateQueries({ queryKey: queryKeys.store(tenantId, storeId) })
      void qc.invalidateQueries({ queryKey: queryKeys.stores(tenantId) })
      void qc.invalidateQueries({ queryKey: queryKeys.ingestSpec(tenantId, storeId) })
      toast.success("저장했습니다")
    },
    onError: async (err) => {
      if (!(err instanceof ApiError)) return
      setIssues(remapMappingIssues(err.body.issues ?? [], values, sanitize(values)))
      setClientError(err.message)
      if (err.status === 412) {
        const latest = await endpoints.getMapping(tenantId, storeId)
        setServerDoc(latest)
        setConflictOpen(true)
      }
    },
  })

  const validate = useMutation({
    mutationFn: async () => {
      const stored = []
      for (const sid of storeIds) {
        try {
          const doc = await endpoints.getMapping(tenantId, sid)
          stored.push({ store_id: sid, mapping: strip(doc) })
        } catch (err) {
          if (!(err instanceof ApiError && err.status === 404)) throw err
        }
      }
      return endpoints.validate(tenantId, {
        mappings: mergeDraftMappings(stored, storeId, sanitize(form.getValues())),
      })
    },
    onSuccess: (res) => setDraftIssues(remapMappingIssues(res.issues, values, sanitize(values))),
  })

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
        event.preventDefault()
        void form.handleSubmit((doc) => save.mutate({ doc, rev: loadedRevision }))()
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [form, loadedRevision, save])

  const documentIssues = useMemo(() => draftIssues.filter((i) => !STORE_CODES.has(i.code)), [draftIssues])
  const storeIssues = useMemo(() => draftIssues.filter((i) => STORE_CODES.has(i.code)), [draftIssues])

  return (
    <div className="space-y-6">
      <UnsavedChangesGuard dirty={dirty} />
      <PageHeader
        title={`매핑 ${storeId}`}
        badges={
          <>
            {pin !== ontology.ontology_version ? <Badge variant="destructive">핀 불일치</Badge> : null}
            {bannerRevision !== null ? <Badge variant="destructive">최신 서버 revision {bannerRevision}</Badge> : null}
          </>
        }
        actions={
          <>
            <Button type="button" variant="outline" onClick={() => validate.mutate()}>
              초안 검증
            </Button>
            <Button
              type="button"
              onClick={() => {
                setClientError("")
                const doc = sanitize(form.getValues())
                for (const em of doc.entities) {
                  const ent = ontology.entities.find((e) => e.name === em.name)
                  if (ent && missingIdKeys(ent.id_keys, em.property_map).length) {
                    setClientError(`${em.name} id_keys가 property_map에 없습니다`)
                    return
                  }
                }
                void form.handleSubmit((next) => save.mutate({ doc: next, rev: loadedRevision }))()
              }}
            >
              저장
            </Button>
          </>
        }
      />
      {notice ? <p className="text-sm">{notice}</p> : null}
      {clientError ? <p className="text-sm text-destructive">{clientError}</p> : null}
      <IssueList issues={issues} onIssueClick={selectIssuePath} names={values} />
      {warnings.length > 0 ? <Badge variant="secondary">snapshot_name_missing</Badge> : null}
      {draftIssues.length > 0 ? (
        <div className="grid gap-3 md:grid-cols-2">
          <Alert>
            <AlertTitle>매핑 문서 검증</AlertTitle>
            <AlertDescription>
              <IssueList issues={documentIssues} onIssueClick={selectIssuePath} names={values} />
            </AlertDescription>
          </Alert>
          <Alert>
            <AlertTitle>저장 후 스토어 동기화</AlertTitle>
            <AlertDescription>
              <IssueList issues={storeIssues} onIssueClick={selectIssuePath} names={values} />
            </AlertDescription>
          </Alert>
        </div>
      ) : null}
      {vector ? (
        <div className="grid gap-4 rounded-lg border p-4 md:grid-cols-2">
          {(qdrant
            ? ([
              ["type_field", "타입 구분 필드", "store_label 값을 담은 payload 필드입니다. 비우면 컬렉션 전체를 씁니다."],
              ["vector_name", "벡터 이름", "비우면 컬렉션의 기본 벡터를 씁니다."],
            ] as const)
            : ([["vector_name", "벡터 컬럼", "비우면 테이블에 하나뿐인 벡터 컬럼을 씁니다."]] as const)
          ).map(([key, label, help]) => (
            <div key={key} className="space-y-1">
              <Label htmlFor={`vector-${key}`}>{label}</Label>
              <Input
                id={`vector-${key}`}
                value={values.vector?.[key] ?? ""}
                onChange={(e) => form.setValue("vector", { ...values.vector, [key]: e.target.value }, { shouldDirty: true })}
              />
              <p className="text-xs text-muted-foreground">{help}</p>
            </div>
          ))}
        </div>
      ) : null}
      <div className="grid gap-4 md:grid-cols-[minmax(12rem,16rem)_minmax(0,1fr)]">
        <nav aria-label="매핑 대상" className="space-y-4 rounded-lg border p-3">
          <section className="space-y-1">
            <h2 className="text-sm font-medium">엔티티</h2>
            {ontology.entities.length === 0 ? <p className="text-sm text-muted-foreground">엔티티가 없습니다</p> : null}
            {ontology.entities.map((entity, i) => {
              const mapped = Boolean((values.entities[i]?.store_label ?? "").trim())
              const status = mapped ? "매핑됨" : "미매핑"
              const selected = selection?.kind === "entity" && selection.index === i
              return (
                <button
                  key={entity.name}
                  type="button"
                  aria-label={`${entity.name} ${status}`}
                  aria-pressed={selected}
                  className={`flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-sm ${selected ? "bg-muted" : "hover:bg-muted/50"}`}
                  onClick={() => setSelection({ kind: "entity", index: i })}
                >
                  <span>{entity.name}</span>
                  <Badge variant={mapped ? "secondary" : "outline"}>{status}</Badge>
                </button>
              )
            })}
          </section>
          {vector ? null : (
          <section className="space-y-1">
            <h2 className="text-sm font-medium">관계</h2>
            {ontology.relationships.length === 0 ? <p className="text-sm text-muted-foreground">관계가 없습니다</p> : null}
            {ontology.relationships.map((rel, i) => {
              const mapped = Boolean((values.relationships[i]?.store_type ?? "").trim())
              const status = mapped ? "매핑됨" : "미매핑"
              const selected = selection?.kind === "relationship" && selection.index === i
              return (
                <button
                  key={rel.name}
                  type="button"
                  aria-label={`${rel.name} ${status}`}
                  aria-pressed={selected}
                  className={`flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-sm ${selected ? "bg-muted" : "hover:bg-muted/50"}`}
                  onClick={() => setSelection({ kind: "relationship", index: i })}
                >
                  <span>{rel.name}</span>
                  <Badge variant={mapped ? "secondary" : "outline"}>{status}</Badge>
                </button>
              )
            })}
          </section>
          )}
        </nav>
        <div>
          {selection?.kind === "entity" && ontology.entities[selection.index] ? (
            <EntityMappingCard
              index={selection.index}
              name={ontology.entities[selection.index].name}
              storeLabel={values.entities[selection.index]?.store_label ?? ""}
              propertyMap={values.entities[selection.index]?.property_map ?? {}}
              entity={ontology.entities[selection.index] as never}
              schema={schema as never}
              warnings={warnings}
              issues={issues}
              keysOnly={vector}
              onLabel={(store_label) => {
                const i = selection.index
                const em = values.entities[i] ?? { name: ontology.entities[i].name, store_label: "", property_map: {} }
                const entities = [...values.entities]
                entities[i] = { ...em, name: ontology.entities[i].name, store_label }
                form.setValue("entities", entities, { shouldDirty: true })
              }}
              onProp={(prop, value) => {
                const i = selection.index
                const em = values.entities[i] ?? { name: ontology.entities[i].name, store_label: "", property_map: {} }
                const entities = [...values.entities]
                entities[i] = { ...em, name: ontology.entities[i].name, property_map: { ...em.property_map, [prop]: value } }
                form.setValue("entities", entities, { shouldDirty: true })
              }}
              onRemove={() => {
                const i = selection.index
                const entities = [...values.entities]
                entities[i] = { name: ontology.entities[i].name, store_label: "", property_map: {} }
                form.setValue("entities", entities, { shouldDirty: true })
              }}
            />
          ) : null}
          {selection?.kind === "relationship" && ontology.relationships[selection.index] ? (
            <RelationshipMappingCard
              index={selection.index}
              name={ontology.relationships[selection.index].name}
              storeType={values.relationships[selection.index]?.store_type ?? ""}
              propertyMap={values.relationships[selection.index]?.property_map ?? {}}
              relationship={ontology.relationships[selection.index] as never}
              schema={schema as never}
              warnings={warnings}
              issues={issues}
              endpointWarning={(() => {
                const rel = ontology.relationships[selection.index]
                const rm = values.relationships[selection.index]
                const mapped = new Set(values.entities.filter((e) => e.store_label.trim()).map((e) => e.name))
                return rm?.store_type.trim() && (!mapped.has(rel.from) || !mapped.has(rel.to))
                  ? "관계 양끝 엔티티를 먼저 매핑하세요"
                  : null
              })()}
              onType={(store_type) => {
                const i = selection.index
                const rm = values.relationships[i] ?? { name: ontology.relationships[i].name, store_type: "", property_map: {} }
                const relationships = [...values.relationships]
                relationships[i] = { ...rm, name: ontology.relationships[i].name, store_type }
                form.setValue("relationships", relationships, { shouldDirty: true })
              }}
              onProp={(prop, value) => {
                const i = selection.index
                const rm = values.relationships[i] ?? { name: ontology.relationships[i].name, store_type: "", property_map: {} }
                const relationships = [...values.relationships]
                relationships[i] = {
                  ...rm,
                  name: ontology.relationships[i].name,
                  property_map: { ...rm.property_map, [prop]: value },
                }
                form.setValue("relationships", relationships, { shouldDirty: true })
              }}
              onRemove={() => {
                const i = selection.index
                const relationships = [...values.relationships]
                relationships[i] = { name: ontology.relationships[i].name, store_type: "", property_map: {} }
                form.setValue("relationships", relationships, { shouldDirty: true })
              }}
            />
          ) : null}
          {!selection ? <p className="text-sm text-muted-foreground">매핑할 엔티티나 관계를 선택하세요</p> : null}
        </div>
      </div>
      {serverDoc ? (
        <ConflictDialog
          open={conflictOpen}
          loadedRevision={loadedRevision ?? 0}
          serverRevision={serverDoc.revision}
          onKeepLocal={() => {
            setConflictOpen(false)
            setBannerRevision(serverDoc.revision)
          }}
          onRestore={() => {
            form.reset(alignMapping(ontology, strip(serverDoc)))
            setLoadedRevision(serverDoc.revision)
            setConflictOpen(false)
            setBannerRevision(null)
          }}
          onOverwrite={() => {
            setConflictOpen(false)
            save.mutate({ doc: form.getValues(), rev: serverDoc.revision })
          }}
        />
      ) : null}
    </div>
  )
}
