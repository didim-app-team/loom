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
import { mergeDraftMappings, snapshotWarnings } from "@/lib/mappingDraft"
import { sanitizePropertyMap } from "@/lib/propertyMap"
import { mappingSchema, missingIdKeys, type Mapping } from "@/schemas/mapping"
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

const STORE_CODES = new Set(["coverage_miss", "ontology_version_mismatch"])

function emptyMapping(storeId: string, version: string): Mapping {
  return { store_id: storeId, ontology_version: version, entities: [], relationships: [] }
}

function strip(doc: MappingDoc): Mapping {
  return {
    store_id: doc.store_id,
    ontology_version: doc.ontology_version,
    entities: doc.entities,
    relationships: doc.relationships,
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
  schema,
  storeIds,
}: {
  tenantId: string
  storeId: string
  ontology: { ontology_version: string; entities: { name: string; id_keys: string[]; properties: { name: string; required: boolean; type: string }[] }[]; relationships: { name: string; from: string; to: string; properties: { name: string; required: boolean; type: string }[] }[] }
  initial: Mapping
  revision?: number
  pin: string
  schema?: { labels: { name: string; properties: { name: string }[] }[]; relationship_types: { name: string; from_labels: string[]; to_labels: string[]; properties: { name: string }[] }[]; store_id: string; captured_at: string }
  storeIds: string[]
}) {
  const qc = useQueryClient()
  const setDirty = useWorkspace((s) => s.setMappingDirty)
  const form = useForm<Mapping>({ resolver: zodResolver(mappingSchema), defaultValues: initial })
  const values = useWatch({ control: form.control }) as Mapping
  const [issues, setIssues] = useState<Issue[]>([])
  const [draftIssues, setDraftIssues] = useState<Issue[]>([])
  const [notice, setNotice] = useState("")
  const [clientError, setClientError] = useState("")
  const [loadedRevision, setLoadedRevision] = useState<number | undefined>(revision)
  const [serverDoc, setServerDoc] = useState<MappingDoc | null>(null)
  const [conflictOpen, setConflictOpen] = useState(false)
  const [bannerRevision, setBannerRevision] = useState<number | null>(null)
  const [entityPick, setEntityPick] = useState("")
  const [relPick, setRelPick] = useState("")
  const dirty = form.formState.isDirty
  const warnings = snapshotWarnings(values, schema)

  useEffect(() => {
    setDirty(dirty)
  }, [dirty, setDirty])
  useEffect(() => () => setDirty(false), [setDirty])

  const unmappedEntities = ontology.entities.filter((e) => !values.entities.some((m) => m.name === e.name))
  const unmappedRels = ontology.relationships.filter((r) => !values.relationships.some((m) => m.name === r.name))

  function sanitize(doc: Mapping): Mapping {
    return {
      ...doc,
      ontology_version: ontology.ontology_version,
      entities: doc.entities.map((e) => ({ ...e, property_map: sanitizePropertyMap(e.property_map) })),
      relationships: doc.relationships.map((r) => ({ ...r, property_map: sanitizePropertyMap(r.property_map) })),
    }
  }

  const save = useMutation({
    mutationFn: async ({ doc, rev }: { doc: Mapping; rev?: number }) => {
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
      setIssues(saved.issues ?? [])
      setNotice(`저장했습니다. 핀 ${saved.store.ontology_version}`)
      setBannerRevision(null)
      setConflictOpen(false)
      form.reset(strip(saved))
      setLoadedRevision(saved.revision)
      void qc.invalidateQueries({ queryKey: queryKeys.mapping(tenantId, storeId) })
      void qc.invalidateQueries({ queryKey: queryKeys.store(tenantId, storeId) })
      void qc.invalidateQueries({ queryKey: queryKeys.stores(tenantId) })
      void qc.invalidateQueries({ queryKey: queryKeys.ingestSpec(tenantId, storeId) })
      toast.success("저장했습니다")
    },
    onError: async (err) => {
      if (!(err instanceof ApiError)) return
      setIssues(err.body.issues ?? [])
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
    onSuccess: (res) => setDraftIssues(res.issues),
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
      <IssueList issues={issues} />
      {warnings.length > 0 ? <Badge variant="secondary">snapshot_name_missing</Badge> : null}
      {draftIssues.length > 0 ? (
        <div className="grid gap-3 md:grid-cols-2">
          <Alert>
            <AlertTitle>매핑 문서 검증</AlertTitle>
            <AlertDescription>
              <IssueList issues={documentIssues} />
            </AlertDescription>
          </Alert>
          <Alert>
            <AlertTitle>저장 후 스토어 동기화</AlertTitle>
            <AlertDescription>
              <IssueList issues={storeIssues} />
            </AlertDescription>
          </Alert>
        </div>
      ) : null}
      <div className="flex gap-2">
        <select aria-label="엔티티 매핑 추가" className="h-8 rounded-lg border px-2 text-sm" value={entityPick} onChange={(e) => setEntityPick(e.target.value)}>
          <option value="">엔티티 선택</option>
          {unmappedEntities.map((e) => (
            <option key={e.name} value={e.name}>
              {e.name}
            </option>
          ))}
        </select>
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            if (!entityPick) return
            form.setValue(
              "entities",
              [...values.entities, { name: entityPick, store_label: "", property_map: {} }],
              { shouldDirty: true },
            )
            setEntityPick("")
          }}
        >
          엔티티 매핑 추가
        </Button>
      </div>
      {values.entities.map((em, i) => (
        <EntityMappingCard
          key={`${em.name}-${i}`}
          index={i}
          name={em.name}
          storeLabel={em.store_label}
          propertyMap={em.property_map}
          entity={ontology.entities.find((e) => e.name === em.name) as never}
          schema={schema as never}
          warnings={warnings}
          issues={issues}
          onLabel={(store_label) => {
            const entities = [...values.entities]
            entities[i] = { ...em, store_label }
            form.setValue("entities", entities, { shouldDirty: true })
          }}
          onProp={(prop, value) => {
            const entities = [...values.entities]
            entities[i] = { ...em, property_map: { ...em.property_map, [prop]: value } }
            form.setValue("entities", entities, { shouldDirty: true })
          }}
          onRemove={() =>
            form.setValue(
              "entities",
              values.entities.filter((_, idx) => idx !== i),
              { shouldDirty: true },
            )
          }
        />
      ))}
      <div className="flex gap-2">
        <select aria-label="관계 매핑 추가" className="h-8 rounded-lg border px-2 text-sm" value={relPick} onChange={(e) => setRelPick(e.target.value)}>
          <option value="">관계 선택</option>
          {unmappedRels.map((r) => (
            <option key={r.name} value={r.name}>
              {r.name}
            </option>
          ))}
        </select>
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            if (!relPick) return
            form.setValue(
              "relationships",
              [...values.relationships, { name: relPick, store_type: "", property_map: {} }],
              { shouldDirty: true },
            )
            setRelPick("")
          }}
        >
          관계 매핑 추가
        </Button>
      </div>
      {values.relationships.map((rm, i) => {
        const rel = ontology.relationships.find((r) => r.name === rm.name)
        const mapped = new Set(values.entities.map((e) => e.name))
        const endpointWarning =
          rel && (!mapped.has(rel.from) || !mapped.has(rel.to)) ? "관계 양끝 엔티티를 먼저 매핑하세요" : null
        return (
          <RelationshipMappingCard
            key={`${rm.name}-${i}`}
            index={i}
            name={rm.name}
            storeType={rm.store_type}
            propertyMap={rm.property_map}
            relationship={rel as never}
            schema={schema as never}
            warnings={warnings}
            issues={issues}
            endpointWarning={endpointWarning}
            onType={(store_type) => {
              const relationships = [...values.relationships]
              relationships[i] = { ...rm, store_type }
              form.setValue("relationships", relationships, { shouldDirty: true })
            }}
            onProp={(prop, value) => {
              const relationships = [...values.relationships]
              relationships[i] = { ...rm, property_map: { ...rm.property_map, [prop]: value } }
              form.setValue("relationships", relationships, { shouldDirty: true })
            }}
            onRemove={() =>
              form.setValue(
                "relationships",
                values.relationships.filter((_, idx) => idx !== i),
                { shouldDirty: true },
              )
            }
          />
        )
      })}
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
            form.reset(strip(serverDoc))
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
