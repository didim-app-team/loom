import { useEffect, useState } from "react"
import { useParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useFieldArray, useForm } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { api, apiText, ApiError, type Issue } from "@/api/client"
import {
  ontologyBodyChanged,
  ontologySchema,
  PROPERTY_TYPES,
  type Ontology,
} from "@/schemas/ontology"
import { useWorkspace } from "@/stores/workspace"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Badge } from "@/components/ui/badge"
import { Checkbox } from "@/components/ui/checkbox"
import { Textarea } from "@/components/ui/textarea"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

type OntologyDoc = Ontology & { revision: number }

const emptyEntity = {
  name: "Person",
  id_keys: ["ext_id"],
  properties: [
    { name: "ext_id", type: "string" as const, required: true },
    { name: "name", type: "string" as const, required: false },
  ],
}

export function OntologyPage() {
  const { tenantId } = useParams()
  const qc = useQueryClient()
  const setDirty = useWorkspace((s) => s.setOntologyDirty)
  const [issues, setIssues] = useState<Issue[]>([])
  const [notice, setNotice] = useState("")
  const [yaml, setYaml] = useState("")
  const query = useQuery({
    queryKey: ["ontology", tenantId],
    queryFn: () => api<OntologyDoc>(`/api/tenants/${tenantId}/ontology`),
    enabled: Boolean(tenantId),
  })
  const form = useForm<Ontology>({
    resolver: zodResolver(ontologySchema),
    defaultValues: { ontology_version: "0.1.0", entities: [], relationships: [] },
  })
  const entities = useFieldArray({ control: form.control, name: "entities" })
  const relationships = useFieldArray({ control: form.control, name: "relationships" })

  useEffect(() => {
    if (!query.data) return
    const { revision: _, ...doc } = query.data
    form.reset(doc)
    setDirty(false)
  }, [query.data, form, setDirty])

  useEffect(() => {
    const sub = form.watch(() => setDirty(true))
    return () => sub.unsubscribe()
  }, [form, setDirty])

  const save = useMutation({
    mutationFn: async (doc: Ontology) => {
      if (!query.data) throw new Error("ontology missing")
      if (ontologyBodyChanged(query.data, doc) && query.data.ontology_version === doc.ontology_version) {
        throw new ApiError(400, {
          error: "validation_failed",
          message: "본문이 바뀌었으면 ontology_version을 올려야 합니다",
          issues: [{ code: "version_not_bumped", path: "ontology_version", severity: "error", message: "version bump required" }],
        })
      }
      return api<OntologyDoc>(`/api/tenants/${tenantId}/ontology`, {
        method: "PUT",
        headers: {
          "content-type": "application/json",
          "If-Match": `"${query.data.revision}"`,
        },
        body: JSON.stringify(doc),
      })
    },
    onSuccess: (saved) => {
      setIssues([])
      setNotice("저장했습니다")
      setDirty(false)
      qc.setQueryData(["ontology", tenantId], saved)
      qc.invalidateQueries({ queryKey: ["tenant", tenantId] })
    },
    onError: async (err) => {
      if (err instanceof ApiError) {
        setIssues(err.body.issues ?? [])
        setNotice(err.message)
        if (err.status === 412) {
          await query.refetch()
          setNotice("다른 저장이 있었습니다. 서버 문서를 다시 불러왔습니다.")
        }
      }
    },
  })

  async function exportYaml() {
    const text = await apiText(`/api/tenants/${tenantId}/ontology.yaml`)
    setYaml(text)
  }

  async function importYaml() {
    if (!query.data) return
    try {
      const saved = await api<OntologyDoc>(`/api/tenants/${tenantId}/ontology.yaml`, {
        method: "PUT",
        headers: { "If-Match": `"${query.data.revision}"` },
        body: yaml,
      })
      qc.setQueryData(["ontology", tenantId], saved)
      setNotice("YAML을 가져왔습니다")
      setIssues([])
    } catch (err) {
      if (err instanceof ApiError) {
        setIssues(err.body.issues ?? [])
        setNotice(err.message)
      }
    }
  }

  if (!query.data) return <p>불러오는 중…</p>
  const values = form.watch()

  return (
    <form className="space-y-6" onSubmit={form.handleSubmit((doc) => save.mutate(doc))}>
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">온톨로지</h1>
        <Button type="submit">저장</Button>
      </div>
      <div className="space-y-1">
        <Label htmlFor="ontology-version">ontology_version</Label>
        <Input id="ontology-version" {...form.register("ontology_version")} />
      </div>
      {notice ? <p className="text-sm">{notice}</p> : null}
      {issues.length > 0 ? (
        <ul className="space-y-1">
          {issues.map((issue, i) => (
            <li key={`${issue.path}-${i}`}>
              <Badge variant={issue.severity === "error" ? "destructive" : "secondary"}>{issue.severity}</Badge>{" "}
              {issue.path}: {issue.message}
            </li>
          ))}
        </ul>
      ) : null}

      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-medium">엔티티</h2>
          <Button type="button" variant="outline" onClick={() => entities.append(emptyEntity)}>
            엔티티 추가
          </Button>
        </div>
        {entities.fields.map((field, ei) => (
          <div key={field.id} className="space-y-2 rounded-lg border p-4">
            <div className="flex gap-2">
              <Input aria-label={`엔티티 ${ei} 이름`} {...form.register(`entities.${ei}.name`)} />
              <Button type="button" variant="ghost" onClick={() => entities.remove(ei)}>
                삭제
              </Button>
            </div>
            <Label>id_keys</Label>
            <Input
              aria-label={`엔티티 ${ei} id_keys`}
              defaultValue={values.entities[ei]?.id_keys.join(",")}
              onBlur={(e) =>
                form.setValue(
                  `entities.${ei}.id_keys`,
                  e.target.value.split(",").map((s) => s.trim()).filter(Boolean),
                  { shouldDirty: true },
                )
              }
            />
            {(values.entities[ei]?.properties ?? []).map((_, pi) => (
              <div key={pi} className="flex items-center gap-2">
                <Input aria-label={`속성 ${pi} 이름`} {...form.register(`entities.${ei}.properties.${pi}.name`)} />
                <Select
                  value={values.entities[ei].properties[pi].type}
                  onValueChange={(type) =>
                    form.setValue(`entities.${ei}.properties.${pi}.type`, type as Ontology["entities"][number]["properties"][number]["type"], {
                      shouldDirty: true,
                    })
                  }
                >
                  <SelectTrigger aria-label={`속성 ${pi} 타입`}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {PROPERTY_TYPES.map((t) => (
                      <SelectItem key={t} value={t}>
                        {t}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Checkbox
                  checked={values.entities[ei].properties[pi].required}
                  onCheckedChange={(required) =>
                    form.setValue(`entities.${ei}.properties.${pi}.required`, Boolean(required), { shouldDirty: true })
                  }
                />
                <span className="text-sm">required</span>
              </div>
            ))}
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() =>
                form.setValue(
                  `entities.${ei}.properties`,
                  [...values.entities[ei].properties, { name: "prop", type: "string", required: false }],
                  { shouldDirty: true },
                )
              }
            >
              속성 추가
            </Button>
          </div>
        ))}
      </section>

      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-medium">관계</h2>
          <Button
            type="button"
            variant="outline"
            onClick={() =>
              relationships.append({
                name: "WORKS_AT",
                from: values.entities[0]?.name ?? "Person",
                to: values.entities[1]?.name ?? values.entities[0]?.name ?? "Organization",
                properties: [],
              })
            }
          >
            관계 추가
          </Button>
        </div>
        {relationships.fields.map((field, ri) => (
          <div key={field.id} className="grid gap-2 rounded-lg border p-4 md:grid-cols-4">
            <Input aria-label={`관계 ${ri} 이름`} {...form.register(`relationships.${ri}.name`)} />
            <Input aria-label={`관계 ${ri} from`} {...form.register(`relationships.${ri}.from`)} />
            <Input aria-label={`관계 ${ri} to`} {...form.register(`relationships.${ri}.to`)} />
            <Button type="button" variant="ghost" onClick={() => relationships.remove(ri)}>
              삭제
            </Button>
          </div>
        ))}
      </section>

      <section className="space-y-2">
        <h2 className="text-lg font-medium">YAML</h2>
        <div className="flex gap-2">
          <Button type="button" variant="outline" onClick={exportYaml}>
           보내기
          </Button>
          <Button type="button" variant="outline" onClick={importYaml}>
            가져오기
          </Button>
        </div>
        <Textarea value={yaml} onChange={(e) => setYaml(e.target.value)} rows={10} />
      </section>
    </form>
  )
}
