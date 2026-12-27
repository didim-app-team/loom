import { useEffect, useState } from "react"
import { useParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { api, ApiError, type Issue } from "@/api/client"
import type { Ontology } from "@/schemas/ontology"
import { missingIdKeys, type Mapping } from "@/schemas/mapping"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Badge } from "@/components/ui/badge"

type OntologyDoc = Ontology & { revision: number }
type MappingDoc = Mapping & { revision: number }
type Store = { ontology_version: string }

export function MappingPage() {
  const { tenantId, storeId } = useParams()
  const qc = useQueryClient()
  const [draft, setDraft] = useState<Mapping | null>(null)
  const [issues, setIssues] = useState<Issue[]>([])
  const [notice, setNotice] = useState("")
  const ontology = useQuery({
    queryKey: ["ontology", tenantId],
    queryFn: () => api<OntologyDoc>(`/api/tenants/${tenantId}/ontology`),
  })
  const mapping = useQuery({
    queryKey: ["mapping", tenantId, storeId],
    queryFn: () => api<MappingDoc>(`/api/tenants/${tenantId}/stores/${storeId}/mapping`),
    retry: false,
  })
  const store = useQuery({
    queryKey: ["store", tenantId, storeId],
    queryFn: () => api<Store>(`/api/tenants/${tenantId}/stores/${storeId}`),
  })

  useEffect(() => {
    if (mapping.data) {
      const { revision: _, ...doc } = mapping.data
      setDraft(doc)
    } else if (ontology.data && storeId) {
      setDraft({
        store_id: storeId,
        ontology_version: ontology.data.ontology_version,
        entities: [],
        relationships: [],
      })
    }
  }, [mapping.data, ontology.data, storeId])

  const save = useMutation({
    mutationFn: async () => {
      if (!draft || !ontology.data) throw new Error("missing")
      for (const em of draft.entities) {
        const ent = ontology.data.entities.find((e) => e.name === em.name)
        if (ent && missingIdKeys(ent.id_keys, em.property_map).length) {
          throw new ApiError(400, {
            error: "validation_failed",
            message: `${em.name} id_keys가 property_map에 없습니다`,
          })
        }
      }
      const headers: Record<string, string> = { "content-type": "application/json" }
      if (mapping.data) headers["If-Match"] = `"${mapping.data.revision}"`
      return api<MappingDoc & { issues: Issue[]; store: Store }>(
        `/api/tenants/${tenantId}/stores/${storeId}/mapping`,
        { method: "PUT", headers, body: JSON.stringify({ ...draft, ontology_version: ontology.data.ontology_version }) },
      )
    },
    onSuccess: (saved) => {
      setIssues(saved.issues ?? [])
      setNotice(`저장했습니다. 핀 ${saved.store.ontology_version}`)
      qc.invalidateQueries({ queryKey: ["mapping", tenantId, storeId] })
      qc.invalidateQueries({ queryKey: ["store", tenantId, storeId] })
      qc.invalidateQueries({ queryKey: ["stores", tenantId] })
      qc.invalidateQueries({ queryKey: ["ingestSpec", tenantId, storeId] })
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setIssues(err.body.issues ?? [])
        setNotice(err.message)
      }
    },
  })

  if (!draft || !ontology.data) return <p>매핑이 없습니다. 도메인 타입을 추가하세요.</p>

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">매핑 {storeId}</h1>
        <Button onClick={() => save.mutate()}>저장</Button>
      </div>
      {store.data && store.data.ontology_version !== ontology.data.ontology_version ? (
        <Badge variant="destructive">핀 불일치</Badge>
      ) : null}
      {notice ? <p className="text-sm">{notice}</p> : null}
      {issues.map((issue, i) => (
        <p key={`${issue.path}-${i}`} className="text-sm">
          <Badge variant={issue.severity === "warning" ? "secondary" : "destructive"}>{issue.severity}</Badge>{" "}
          {issue.path}: {issue.message}
        </p>
      ))}
      <Button
        variant="outline"
        onClick={() =>
          setDraft({
            ...draft,
            entities: [
              ...draft.entities,
              { name: ontology.data.entities[0]?.name ?? "Person", store_label: "", property_map: {} },
            ],
          })
        }
      >
        엔티티 매핑 추가
      </Button>
      {draft.entities.map((em, i) => {
        const ent = ontology.data.entities.find((e) => e.name === em.name)
        return (
          <div key={i} className="space-y-2 rounded-lg border p-4">
            <Input
              aria-label={`매핑 엔티티 ${i}`}
              value={em.name}
              onChange={(e) => {
                const entities = [...draft.entities]
                entities[i] = { ...em, name: e.target.value }
                setDraft({ ...draft, entities })
              }}
            />
            <Input
              aria-label={`store_label ${i}`}
              placeholder="store_label"
              value={em.store_label}
              onChange={(e) => {
                const entities = [...draft.entities]
                entities[i] = { ...em, store_label: e.target.value }
                setDraft({ ...draft, entities })
              }}
            />
            {(ent?.properties ?? []).map((prop) => (
              <div key={prop.name} className="flex items-center gap-2">
                <span className="w-24 text-sm">{prop.name}</span>
                <Input
                  aria-label={`${em.name} ${prop.name}`}
                  value={em.property_map[prop.name] ?? ""}
                  onChange={(e) => {
                    const entities = [...draft.entities]
                    entities[i] = {
                      ...em,
                      property_map: { ...em.property_map, [prop.name]: e.target.value },
                    }
                    setDraft({ ...draft, entities })
                  }}
                />
              </div>
            ))}
          </div>
        )
      })}
      <Button
        variant="outline"
        onClick={() =>
          setDraft({
            ...draft,
            relationships: [
              ...draft.relationships,
              { name: ontology.data.relationships[0]?.name ?? "WORKS_AT", store_type: "", property_map: {} },
            ],
          })
        }
      >
        관계 매핑 추가
      </Button>
      {draft.relationships.map((rm, i) => (
        <div key={i} className="grid gap-2 rounded-lg border p-4 md:grid-cols-2">
          <Input
            aria-label={`매핑 관계 ${i}`}
            value={rm.name}
            onChange={(e) => {
              const relationships = [...draft.relationships]
              relationships[i] = { ...rm, name: e.target.value }
              setDraft({ ...draft, relationships })
            }}
          />
          <Input
            aria-label={`store_type ${i}`}
            placeholder="store_type"
            value={rm.store_type}
            onChange={(e) => {
              const relationships = [...draft.relationships]
              relationships[i] = { ...rm, store_type: e.target.value }
              setDraft({ ...draft, relationships })
            }}
          />
        </div>
      ))}
    </div>
  )
}
