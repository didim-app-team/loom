import { useState } from "react"
import { Link, useParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { api, ApiError } from "@/api/client"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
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

type Store = { id: string; kind: string; ontology_version: string; revision: number }

export function StoresPage() {
  const { tenantId } = useParams()
  const qc = useQueryClient()
  const [id, setId] = useState("")
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const stores = useQuery({
    queryKey: ["stores", tenantId],
    queryFn: () => api<{ items: Store[] }>(`/api/tenants/${tenantId}/stores`),
  })
  const create = useMutation({
    mutationFn: () =>
      api(`/api/tenants/${tenantId}/stores`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ id, kind: "memory" }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["stores", tenantId] })
      setId("")
    },
  })
  const remove = useMutation({
    mutationFn: (sid: string) => api(`/api/tenants/${tenantId}/stores/${sid}`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["stores", tenantId] })
      setDeleteId(null)
    },
  })

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">스토어</h1>
      {(stores.data?.items.length ?? 0) === 0 ? (
        <p className="text-muted-foreground">스토어가 없습니다. memory 스토어를 등록하세요.</p>
      ) : null}
      <form
        className="flex items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          create.mutate()
        }}
      >
        <div className="space-y-1">
          <Label htmlFor="store-id">id</Label>
          <Input id="store-id" value={id} onChange={(e) => setId(e.target.value)} />
        </div>
        <Button type="submit">등록</Button>
      </form>
      {create.error instanceof ApiError ? <p className="text-sm text-destructive">{create.error.message}</p> : null}
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>id</TableHead>
            <TableHead>kind</TableHead>
            <TableHead>핀</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {(stores.data?.items ?? []).map((s) => (
            <TableRow key={s.id}>
              <TableCell>
                <Link className="underline" to={`/t/${tenantId}/stores/${s.id}`}>
                  {s.id}
                </Link>
              </TableCell>
              <TableCell>{s.kind}</TableCell>
              <TableCell>{s.ontology_version}</TableCell>
              <TableCell>
                <Button variant="destructive" size="sm" onClick={() => setDeleteId(s.id)}>
                  삭제
                </Button>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <Dialog open={deleteId !== null} onOpenChange={(open) => !open && setDeleteId(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>스토어 삭제</DialogTitle>
          </DialogHeader>
          <p>스냅샷과 매핑도 함께 삭제됩니다.</p>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteId(null)}>
              취소
            </Button>
            <Button variant="destructive" onClick={() => deleteId && remove.mutate(deleteId)}>
              삭제
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
