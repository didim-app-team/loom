import { lazy, Suspense, useEffect, useState } from "react"
import { useParams } from "react-router-dom"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useForm, useWatch } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { toast } from "sonner"
import { endpoints } from "@/api/endpoints"
import { queryKeys } from "@/api/queryKeys"
import { useOntology } from "@/api/queries"
import { ApiError, type Issue } from "@/api/client"
import type { OntologyDoc } from "@/api/types"
import { bumpSemver } from "@/lib/semver"
import { ontologyBodyChanged, ontologySchema, type Ontology } from "@/schemas/ontology"
import { nextEntityName, nextRelationshipName, selectionFromIssuePath } from "@/lib/ontologyGraph"
import { focusIssuePath } from "@/lib/issuePath"
import { useWorkspace } from "@/stores/workspace"
import { AsyncState } from "@/components/common/AsyncState"
import { ConflictDialog } from "@/components/common/ConflictDialog"
import { IssueList } from "@/components/common/IssueList"
import { PageHeader } from "@/components/common/PageHeader"
import { UnsavedChangesGuard } from "@/components/common/UnsavedChangesGuard"
import { EntityEditor } from "@/components/ontology/EntityEditor"
import { RelationshipEditor } from "@/components/ontology/RelationshipEditor"
import { YamlPanel } from "@/components/ontology/YamlPanel"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"

const OntologyGraphCanvas = lazy(() =>
  import("@/components/ontology/OntologyGraphCanvas").then((m) => ({ default: m.OntologyGraphCanvas })),
)

const STORE_CODES = new Set(["coverage_miss", "ontology_version_mismatch"])

function strip(doc: OntologyDoc): Ontology {
  return {
    ontology_version: doc.ontology_version,
    entities: doc.entities,
    relationships: doc.relationships,
  }
}

export function OntologyPage() {
  const { tenantId = "" } = useParams()
  const query = useOntology(tenantId)
  return (
    <AsyncState
      loading={query.isLoading}
      error={query.error instanceof Error ? query.error.message : null}
      onRetry={() => void query.refetch()}
    >
      {query.data ? <OntologyEditor tenantId={tenantId} initial={query.data} /> : null}
    </AsyncState>
  )
}

function OntologyEditor({ tenantId, initial }: { tenantId: string; initial: OntologyDoc }) {
  const qc = useQueryClient()
  const setDirty = useWorkspace((s) => s.setOntologyDirty)
  const form = useForm<Ontology>({
    resolver: zodResolver(ontologySchema),
    defaultValues: strip(initial),
  })
  const values = useWatch({ control: form.control }) as Ontology
  const [tab, setTab] = useState("graph")
  const [selection, setSelection] = useState<{ kind: "entity" | "relationship"; index: number } | null>(null)
  const [issues, setIssues] = useState<Issue[]>([])
  const [draftIssues, setDraftIssues] = useState<Issue[]>([])
  const [yaml, setYaml] = useState("")
  const [yamlIssues, setYamlIssues] = useState<Issue[]>([])
  const [notice, setNotice] = useState("")
  const [loadedRevision, setLoadedRevision] = useState(initial.revision)
  const [baseline, setBaseline] = useState(initial)
  const [serverDoc, setServerDoc] = useState<OntologyDoc | null>(null)
  const [conflictOpen, setConflictOpen] = useState(false)
  const [bannerRevision, setBannerRevision] = useState<number | null>(null)
  const dirty = form.formState.isDirty

  useEffect(() => {
    setDirty(dirty)
  }, [dirty, setDirty])

  useEffect(() => () => setDirty(false), [setDirty])

  const bodyChanged = ontologyBodyChanged(baseline, values)

  async function persist(doc: Ontology, revision: number) {
    if (ontologyBodyChanged(baseline, doc) && baseline.ontology_version === doc.ontology_version) {
      throw new ApiError(400, {
        error: "validation_failed",
        message: "본문이 바뀌었으면 ontology_version을 올려야 합니다",
        issues: [{ code: "version_not_bumped", path: "ontology_version", severity: "error", message: "version bump required" }],
      })
    }
    return endpoints.putOntology(tenantId, doc, revision)
  }

  const save = useMutation({
    mutationFn: ({ doc, revision }: { doc: Ontology; revision: number }) => persist(doc, revision),
    onSuccess: (saved) => {
      setIssues([])
      setBannerRevision(null)
      setConflictOpen(false)
      setNotice("저장했습니다")
      form.reset(strip(saved))
      setLoadedRevision(saved.revision)
      setBaseline(saved)
      qc.setQueryData(queryKeys.ontology(tenantId), saved)
      void qc.invalidateQueries({ queryKey: queryKeys.tenant(tenantId) })
      toast.success("저장했습니다")
    },
    onError: async (err) => {
      if (!(err instanceof ApiError)) return
      const nextIssues = err.body.issues ?? []
      setIssues(nextIssues)
      const first = nextIssues.map((issue) => selectionFromIssuePath(issue.path)).find(Boolean)
      if (first) setSelection(first)
      setNotice(err.message)
      toast.error(err.message)
      if (err.status === 412) {
        const latest = await endpoints.getOntology(tenantId)
        setServerDoc(latest)
        setConflictOpen(true)
      }
    },
  })

  const validate = useMutation({
    mutationFn: () => endpoints.validate(tenantId, { ontology: form.getValues() }),
    onSuccess: (res) => {
      setDraftIssues(res.issues)
      const first = res.issues.map((issue) => selectionFromIssuePath(issue.path)).find(Boolean)
      if (first) setSelection(first)
    },
  })

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
        event.preventDefault()
        void form.handleSubmit((doc) => save.mutate({ doc, revision: loadedRevision }))()
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [form, loadedRevision, save])

  async function importYaml() {
    try {
      const saved = await endpoints.putOntologyYaml(tenantId, yaml, loadedRevision)
      qc.setQueryData(queryKeys.ontology(tenantId), saved)
      form.reset(strip(saved))
      setLoadedRevision(saved.revision)
      setBaseline(saved)
      setYamlIssues([])
      toast.success("YAML을 가져왔습니다")
    } catch (err) {
      if (err instanceof ApiError) {
        setYamlIssues(err.body.issues ?? [])
        toast.error(err.message)
      }
    }
  }

  const documentIssues = draftIssues.filter((i) => !STORE_CODES.has(i.code))
  const storeIssues = draftIssues.filter((i) => STORE_CODES.has(i.code))

  const selected =
    selection &&
    ((selection.kind === "entity" && selection.index < values.entities.length) ||
      (selection.kind === "relationship" && selection.index < values.relationships.length))
      ? selection
      : null

  function selectIssue(path: string) {
    const next = selectionFromIssuePath(path)
    if (!next) return
    if (tab !== "list") setTab("graph")
    setSelection(next)
    window.setTimeout(() => focusIssuePath(path), 100)
  }

  function addEntity() {
    const entities = form.getValues("entities")
    const name = nextEntityName(entities)
    form.setValue(
      "entities",
      [
        ...entities,
        {
          name,
          id_keys: ["ext_id"],
          properties: [
            { name: "ext_id", type: "string", required: true },
            { name: "name", type: "string", required: false },
          ],
        },
      ],
      { shouldDirty: true },
    )
    if (tab !== "list") setTab("graph")
    setSelection({ kind: "entity", index: entities.length })
  }

  function addRelationship() {
    const entities = form.getValues("entities")
    const relationships = form.getValues("relationships")
    form.setValue(
      "relationships",
      [
        ...relationships,
        {
          name: nextRelationshipName(relationships),
          from: entities[0]?.name ?? "Person",
          to: entities[1]?.name ?? entities[0]?.name ?? "Organization",
          properties: [],
        },
      ],
      { shouldDirty: true },
    )
    setSelection({ kind: "relationship", index: relationships.length })
  }

  function connectEntities(from: number, to: number) {
    const entities = form.getValues("entities")
    const relationships = form.getValues("relationships")
    if (!entities[from] || !entities[to]) return
    form.setValue(
      "relationships",
      [
        ...relationships,
        { name: nextRelationshipName(relationships), from: entities[from].name, to: entities[to].name, properties: [] },
      ],
      { shouldDirty: true },
    )
    setSelection({ kind: "relationship", index: relationships.length })
  }

  return (
    <form className="space-y-6" onSubmit={form.handleSubmit((doc) => save.mutate({ doc, revision: loadedRevision }))}>
      <UnsavedChangesGuard dirty={dirty} />
      <PageHeader
        title="온톨로지"
        badges={
          <>
            {bodyChanged ? <Badge variant="secondary">본문 변경</Badge> : null}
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
              variant="outline"
              onClick={() => {
                form.reset(strip(baseline))
                setIssues([])
              }}
            >
              되돌리기
            </Button>
            <Button type="submit" disabled={save.isPending}>
              저장
            </Button>
          </>
        }
      />
      <div className="flex flex-wrap items-end gap-2">
        <div className="space-y-1">
          <Label htmlFor="ontology-version">ontology_version</Label>
          <Input id="ontology-version" {...form.register("ontology_version")} />
        </div>
        {(["patch", "minor", "major"] as const).map((kind) => (
          <Button
            key={kind}
            type="button"
            variant="outline"
            onClick={() =>
              form.setValue("ontology_version", bumpSemver(form.getValues("ontology_version"), kind), {
                shouldDirty: true,
              })
            }
          >
            +{kind}
          </Button>
        ))}
      </div>
      {notice ? <p className="text-sm">{notice}</p> : null}
      <IssueList issues={issues} onIssueClick={selectIssue} names={values} />
      {draftIssues.length > 0 ? (
        <div className="grid gap-3 md:grid-cols-2">
          <Alert>
            <AlertTitle>문서 검증</AlertTitle>
            <AlertDescription>
              <IssueList issues={documentIssues} onIssueClick={selectIssue} names={values} />
            </AlertDescription>
          </Alert>
          <Alert>
            <AlertTitle>저장 후 스토어 동기화</AlertTitle>
            <AlertDescription>
              <IssueList issues={storeIssues} onIssueClick={selectIssue} names={values} />
            </AlertDescription>
          </Alert>
        </div>
      ) : null}
      <Tabs
        value={tab}
        onValueChange={(next) => {
          setTab(next)
          setSelection(null)
        }}
      >
        <div role="toolbar" aria-label="온톨로지 보기" className="flex items-center justify-between gap-2">
          <TabsList>
            <TabsTrigger value="graph">그래프</TabsTrigger>
            <TabsTrigger value="list">목록</TabsTrigger>
            <TabsTrigger value="yaml">YAML</TabsTrigger>
          </TabsList>
          {tab === "graph" && values.entities.length > 0 ? (
            <Button type="button" variant="outline" onClick={addEntity}>
              엔티티 추가
            </Button>
          ) : null}
        </div>
        <TabsContent value="graph">
          <Suspense fallback={<p>그래프를 불러오는 중…</p>}>
            <OntologyGraphCanvas
              ontology={values}
              onSelectEntity={(index) => setSelection({ kind: "entity", index })}
              onSelectRelationship={(index) => setSelection({ kind: "relationship", index })}
              onEditEntity={(index) => {
                setSelection({ kind: "entity", index })
                window.setTimeout(() => focusIssuePath(`entities[${index}].name`), 100)
              }}
              onEditRelationship={(index) => {
                setSelection({ kind: "relationship", index })
                window.setTimeout(() => focusIssuePath(`relationships[${index}].name`), 100)
              }}
              onAddEntity={addEntity}
              onConnect={connectEntities}
            />
          </Suspense>
        </TabsContent>
        <TabsContent value="list">
          <div className="space-y-4">
            <section className="space-y-1 rounded-lg border p-3">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-medium">엔티티</h2>
                <Button type="button" variant="outline" size="sm" onClick={addEntity}>
                  엔티티 추가
                </Button>
              </div>
              {values.entities.length === 0 ? <p className="text-sm text-muted-foreground">엔티티가 없습니다</p> : null}
              {values.entities.map((entity, i) => (
                <button
                  key={`${entity.name}-${i}`}
                  type="button"
                  aria-label={entity.name}
                  aria-pressed={selected?.kind === "entity" && selected.index === i}
                  className={`flex w-full items-center rounded-md px-2 py-1.5 text-left text-sm ${selected?.kind === "entity" && selected.index === i ? "bg-muted" : "hover:bg-muted/50"}`}
                  onClick={() => setSelection({ kind: "entity", index: i })}
                >
                  {entity.name}
                </button>
              ))}
            </section>
            <section className="space-y-1 rounded-lg border p-3">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-medium">관계</h2>
                <Button type="button" variant="outline" size="sm" onClick={addRelationship}>
                  관계 추가
                </Button>
              </div>
              {values.relationships.length === 0 ? <p className="text-sm text-muted-foreground">관계가 없습니다</p> : null}
              {values.relationships.map((rel, i) => (
                <button
                  key={`${rel.name}-${i}`}
                  type="button"
                  aria-label={rel.name}
                  aria-pressed={selected?.kind === "relationship" && selected.index === i}
                  className={`flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-sm ${selected?.kind === "relationship" && selected.index === i ? "bg-muted" : "hover:bg-muted/50"}`}
                  onClick={() => setSelection({ kind: "relationship", index: i })}
                >
                  <span>{rel.name}</span>
                  <span className="text-muted-foreground">
                    {rel.from} → {rel.to}
                  </span>
                </button>
              ))}
            </section>
          </div>
        </TabsContent>
        <TabsContent value="yaml">
          <YamlPanel
            yaml={yaml}
            issues={yamlIssues}
            onYamlChange={setYaml}
            onExport={async () => setYaml(await endpoints.getOntologyYaml(tenantId))}
            names={values}
            onImport={() => void importYaml()}
          />
        </TabsContent>
      </Tabs>
      <Dialog
        open={(tab === "graph" || tab === "list") && selected !== null}
        onOpenChange={(open) => !open && setSelection(null)}
      >
        <DialogContent className="max-h-[min(90vh,40rem)] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{selected?.kind === "relationship" ? "관계" : "엔티티"}</DialogTitle>
          </DialogHeader>
          {selected?.kind === "entity" ? (
            <EntityEditor form={form} issues={issues} entityIndex={selected.index} />
          ) : selected?.kind === "relationship" ? (
            <RelationshipEditor form={form} issues={issues} relationshipIndex={selected.index} />
          ) : null}
        </DialogContent>
      </Dialog>
      {serverDoc ? (
        <ConflictDialog
          open={conflictOpen}
          loadedRevision={loadedRevision}
          serverRevision={serverDoc.revision}
          onKeepLocal={() => {
            setConflictOpen(false)
            setBannerRevision(serverDoc.revision)
          }}
          onRestore={() => {
            form.reset(strip(serverDoc))
            setLoadedRevision(serverDoc.revision)
            setBaseline(serverDoc)
            qc.setQueryData(queryKeys.ontology(tenantId), serverDoc)
            setConflictOpen(false)
            setBannerRevision(null)
          }}
          onOverwrite={() => {
            setConflictOpen(false)
            save.mutate({ doc: form.getValues(), revision: serverDoc.revision })
          }}
        />
      ) : null}
    </form>
  )
}
