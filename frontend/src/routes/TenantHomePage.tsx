import { useState } from "react"
import { Link, useNavigate, useParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { api, type Issue } from "@/api/client"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

type Tenant = { id: string; name: string; ontology_version: string; revision: number }

export function TenantHomePage() {
  const { tenantId } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [confirm, setConfirm] = useState(false)
  const tenant = useQuery({
    queryKey: ["tenant", tenantId],
    queryFn: () => api<Tenant>(`/api/tenants/${tenantId}`),
    enabled: Boolean(tenantId),
  })
  const validate = useMutation({
    mutationFn: () =>
      api<{ ok: boolean; issues: Issue[] }>(`/api/tenants/${tenantId}/validate`, { method: "POST" }),
  })
  const remove = useMutation({
    mutationFn: () => api(`/api/tenants/${tenantId}`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["tenants"] })
      navigate("/")
    },
  })

  if (!tenant.data) return <p>불러오는 중…</p>

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold">{tenant.data.name}</h1>
          <p className="text-sm text-muted-foreground">
            {tenant.data.id} · {tenant.data.ontology_version} · revision {tenant.data.revision}
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" render={<Link to={`/t/${tenantId}/ontology`} />}>
            온톨로지
          </Button>
          <Button variant="outline" render={<Link to={`/t/${tenantId}/stores`} />}>
            스토어
          </Button>
          <Button onClick={() => validate.mutate()}>검증</Button>
          <Button variant="destructive" onClick={() => setConfirm(true)}>
            삭제
          </Button>
        </div>
      </div>
      {validate.data ? (
        <div className="space-y-2">
          <Badge variant={validate.data.ok ? "secondary" : "destructive"}>
            {validate.data.ok ? "ok" : "error"}
          </Badge>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>path</TableHead>
                <TableHead>code</TableHead>
                <TableHead>message</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {validate.data.issues.map((issue, i) => (
                <TableRow key={`${issue.path}-${i}`}>
                  <TableCell>{issue.path}</TableCell>
                  <TableCell>{issue.code}</TableCell>
                  <TableCell>{issue.message}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      ) : null}
      <Dialog open={confirm} onOpenChange={setConfirm}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>테넌트 삭제</DialogTitle>
          </DialogHeader>
          <p>스토어와 매핑도 함께 삭제됩니다.</p>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirm(false)}>
              취소
            </Button>
            <Button variant="destructive" onClick={() => remove.mutate()}>
              삭제
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
