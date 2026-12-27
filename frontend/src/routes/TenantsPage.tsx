import { useState } from "react"
import { Link } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useForm } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { z } from "zod"
import { api, ApiError } from "@/api/client"
import { tenantId } from "@/schemas/ontology"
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

type Tenant = { id: string; name: string; ontology_version: string; revision: number }

const createSchema = z.object({
  id: tenantId,
  name: z.string().min(1, "이름 필요"),
})

export function TenantsPage() {
  const qc = useQueryClient()
  const tenants = useQuery({
    queryKey: ["tenants"],
    queryFn: () => api<{ items: Tenant[] }>("/api/tenants"),
  })
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const form = useForm({ resolver: zodResolver(createSchema), defaultValues: { id: "", name: "" } })
  const create = useMutation({
    mutationFn: (body: { id: string; name: string }) =>
      api<Tenant>("/api/tenants", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["tenants"] })
      form.reset()
    },
  })
  const remove = useMutation({
    mutationFn: (id: string) => api(`/api/tenants/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["tenants"] })
      setDeleteId(null)
    },
  })

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">테넌트</h1>
      {(tenants.data?.items.length ?? 0) === 0 ? (
        <p className="text-muted-foreground">테넌트가 없습니다. 아래에서 생성하세요.</p>
      ) : null}
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={form.handleSubmit((values) => create.mutate(values))}
      >
        <div className="space-y-1">
          <Label htmlFor="tenant-id">id</Label>
          <Input id="tenant-id" {...form.register("id")} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="tenant-name">이름</Label>
          <Input id="tenant-name" {...form.register("name")} />
        </div>
        <Button type="submit">생성</Button>
      </form>
      {form.formState.errors.id ? <p className="text-sm text-destructive">{form.formState.errors.id.message}</p> : null}
      {create.error instanceof ApiError ? <p className="text-sm text-destructive">{create.error.message}</p> : null}
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>id</TableHead>
            <TableHead>이름</TableHead>
            <TableHead>버전</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {(tenants.data?.items ?? []).map((t) => (
            <TableRow key={t.id}>
              <TableCell>
                <Link className="underline" to={`/t/${t.id}`}>
                  {t.id}
                </Link>
              </TableCell>
              <TableCell>{t.name}</TableCell>
              <TableCell>{t.ontology_version}</TableCell>
              <TableCell>
                <Button variant="destructive" size="sm" onClick={() => setDeleteId(t.id)}>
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
            <DialogTitle>테넌트 삭제</DialogTitle>
          </DialogHeader>
          <p>스토어와 매핑도 함께 삭제됩니다.</p>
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
