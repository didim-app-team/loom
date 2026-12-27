import { useMemo, useState } from "react"
import { Link, useNavigate, useParams } from "react-router-dom"
import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query"
import { endpoints } from "@/api/endpoints"
import { queryKeys } from "@/api/queryKeys"
import { useOntology, useStores, useTenant } from "@/api/queries"
import { ApiError, type Issue } from "@/api/client"
import { issueHref } from "@/lib/issueHref"
import { displayIssuePath } from "@/lib/issuePath"
import { AsyncState } from "@/components/common/AsyncState"
import { ConfirmDialog } from "@/components/common/ConfirmDialog"
import { PageHeader } from "@/components/common/PageHeader"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

export function TenantHomePage() {
  const { tenantId = "" } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [confirm, setConfirm] = useState(false)
  const [name, setName] = useState<string | null>(null)
  const [filter, setFilter] = useState<"all" | "error" | "warning">("all")
  const tenant = useTenant(tenantId)
  const ontology = useOntology(tenantId)
  const stores = useStores(tenantId)
  const validate = useMutation({
    mutationFn: () => endpoints.validate(tenantId),
  })
  const mappingQueries = useQueries({
    queries: (stores.data?.items ?? []).map((store) => ({
      queryKey: queryKeys.mapping(tenantId, store.id),
      queryFn: async () => {
        try {
          return await endpoints.getMapping(tenantId, store.id)
        } catch (err) {
          if (err instanceof ApiError && err.status === 404) return null
          throw err
        }
      },
      enabled: Boolean(validate.data?.issues.length),
      retry: false,
    })),
  })
  const rename = useMutation({
    mutationFn: (next: string) => endpoints.updateTenant(tenantId, next),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.tenant(tenantId) })
      void qc.invalidateQueries({ queryKey: queryKeys.tenants })
    },
  })
  const remove = useMutation({
    mutationFn: () => endpoints.deleteTenant(tenantId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.tenants })
      navigate("/")
    },
  })

  const missing = tenant.error instanceof ApiError && tenant.error.status === 404
  const mismatches = (stores.data?.items ?? []).filter(
    (s) => tenant.data && s.ontology_version !== tenant.data.ontology_version,
  )
  const issues = useMemo(() => {
    const all = validate.data?.issues ?? []
    return filter === "all" ? all : all.filter((issue) => issue.severity === filter)
  }, [filter, validate.data])
  const mappings = mappingQueries.flatMap((query) => (query.data ? [query.data] : []))

  function namesForIssue(path: string) {
    const mappingish = /^(entities|relationships)\[\d+]\.(store_label|store_type|property_map)/.test(path)
    if (!mappingish) return ontology.data
    const match = path.match(/^(entities|relationships)\[(\d+)]/)
    if (!match) return undefined
    const kind = match[1] as "entities" | "relationships"
    const index = Number(match[2])
    const names = [...new Set(mappings.map((mapping) => mapping[kind][index]?.name).filter(Boolean))]
    if (names.length !== 1) return undefined
    return mappings.find((mapping) => mapping[kind][index]?.name === names[0])
  }

  if (missing) {
    return (
      <AsyncState error="테넌트를 찾을 수 없습니다" onRetry={() => void tenant.refetch()}>
        {null}
      </AsyncState>
    )
  }

  return (
    <AsyncState
      loading={tenant.isLoading}
      error={tenant.error instanceof Error ? tenant.error.message : null}
      onRetry={() => void tenant.refetch()}
    >
      {tenant.data ? (
        <div className="space-y-6">
          <PageHeader
            title={tenant.data.name}
            description={`${tenant.data.id} · ${tenant.data.ontology_version} · revision ${tenant.data.revision}`}
            actions={
              <>
                <Button variant="outline" nativeButton={false} render={<Link to={`/t/${tenantId}/ontology`} />}>
                  온톨로지
                </Button>
                <Button variant="outline" nativeButton={false} render={<Link to={`/t/${tenantId}/stores`} />}>
                  스토어
                </Button>
                <Button onClick={() => validate.mutate()} disabled={validate.isPending}>
                  검증
                </Button>
                <Button variant="destructive" onClick={() => setConfirm(true)}>
                  삭제
                </Button>
              </>
            }
          />
          {ontology.error ? <p className="text-sm text-destructive">온톨로지를 불러오지 못했습니다.</p> : null}
          {stores.error ? <p className="text-sm text-destructive">스토어 목록을 불러오지 못했습니다.</p> : null}
          <p className="text-sm text-muted-foreground">
            엔티티 {ontology.data?.entities.length ?? 0} · 관계 {ontology.data?.relationships.length ?? 0} · 스토어{" "}
            {stores.data?.items.length ?? 0}
          </p>
          {mismatches.length > 0 ? (
            <Alert variant="destructive">
              <AlertDescription>
                핀 불일치{" "}
                {mismatches.map((s) => (
                  <Link key={s.id} className="underline" to={`/t/${tenantId}/stores/${s.id}`}>
                    {s.id}
                  </Link>
                ))}
              </AlertDescription>
            </Alert>
          ) : null}
          <form
            className="flex items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              rename.mutate(name ?? tenant.data?.name ?? "")
            }}
          >
            <div className="space-y-1">
              <Label htmlFor="tenant-rename">이름</Label>
              <Input
                id="tenant-rename"
                value={name ?? tenant.data.name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <Button type="submit" disabled={rename.isPending}>
              이름 저장
            </Button>
          </form>
          {validate.data ? (
            validate.data.issues.length === 0 ? (
              <p>검증을 통과했습니다</p>
            ) : (
              <div className="space-y-2">
                <div className="flex gap-2">
                  {(["all", "error", "warning"] as const).map((value) => (
                    <Button key={value} type="button" variant={filter === value ? "default" : "outline"} onClick={() => setFilter(value)}>
                      {value}
                    </Button>
                  ))}
                </div>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>severity</TableHead>
                      <TableHead>path</TableHead>
                      <TableHead>code</TableHead>
                      <TableHead>message</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {issues.map((issue: Issue, i) => (
                      <TableRow key={`${issue.path}-${i}`}>
                        <TableCell>
                          <Badge variant={issue.severity === "error" ? "destructive" : "secondary"}>{issue.severity}</Badge>
                        </TableCell>
                        <TableCell>
                          <button type="button" className="underline" onClick={() => navigate(issueHref(tenantId, issue.path, issue.code))}>
                            {displayIssuePath(issue.path, namesForIssue(issue.path))}
                          </button>
                        </TableCell>
                        <TableCell>{issue.code}</TableCell>
                        <TableCell>{issue.message}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            )
          ) : null}
          <ConfirmDialog
            open={confirm}
            title="테넌트 삭제"
            description="스토어와 매핑도 함께 삭제됩니다."
            pending={remove.isPending}
            error={remove.error instanceof ApiError ? remove.error.message : null}
            onCancel={() => setConfirm(false)}
            onConfirm={() => remove.mutate()}
          />
        </div>
      ) : null}
    </AsyncState>
  )
}
