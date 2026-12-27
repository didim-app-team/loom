import { useMemo, useState } from "react"
import { Link } from "react-router-dom"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useForm } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { z } from "zod"
import { endpoints } from "@/api/endpoints"
import { queryKeys } from "@/api/queryKeys"
import { useTenants } from "@/api/queries"
import { ApiError } from "@/api/client"
import { tenantId } from "@/schemas/ontology"
import { AsyncState } from "@/components/common/AsyncState"
import { ConfirmDialog } from "@/components/common/ConfirmDialog"
import { PageHeader } from "@/components/common/PageHeader"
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

const createSchema = z.object({
  id: tenantId,
  name: z.string().min(1, "이름 필요"),
})

export function TenantsPage() {
  const qc = useQueryClient()
  const tenants = useTenants()
  const [query, setQuery] = useState("")
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const form = useForm({ resolver: zodResolver(createSchema), defaultValues: { id: "", name: "" } })
  const create = useMutation({
    mutationFn: endpoints.createTenant,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.tenants })
      form.reset()
    },
  })
  const remove = useMutation({
    mutationFn: (id: string) => endpoints.deleteTenant(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.tenants })
      setDeleteId(null)
    },
  })
  const items = useMemo(() => {
    const q = query.trim().toLowerCase()
    return (tenants.data?.items ?? []).filter(
      (t) => !q || t.id.toLowerCase().includes(q) || t.name.toLowerCase().includes(q),
    )
  }, [query, tenants.data])

  return (
    <div className="space-y-6">
      <PageHeader title="테넌트" description="테넌트와 공통 온톨로지를 관리합니다." />
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={form.handleSubmit((values) => create.mutate(values))}
      >
        <div className="space-y-1">
          <Label htmlFor="tenant-id">id</Label>
          <Input
            id="tenant-id"
            aria-invalid={Boolean(form.formState.errors.id)}
            aria-describedby={form.formState.errors.id ? "tenant-id-error" : undefined}
            {...form.register("id")}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="tenant-name">이름</Label>
          <Input
            id="tenant-name"
            aria-invalid={Boolean(form.formState.errors.name)}
            aria-describedby={form.formState.errors.name ? "tenant-name-error" : undefined}
            {...form.register("name")}
          />
        </div>
        <Button type="submit" disabled={create.isPending}>
          생성
        </Button>
      </form>
      {form.formState.errors.id ? (
        <p id="tenant-id-error" className="text-sm text-destructive">
          {form.formState.errors.id.message}
        </p>
      ) : null}
      {form.formState.errors.name ? (
        <p id="tenant-name-error" className="text-sm text-destructive">
          {form.formState.errors.name.message}
        </p>
      ) : null}
      {create.error instanceof ApiError ? <p className="text-sm text-destructive">{create.error.message}</p> : null}
      <div className="space-y-1">
        <Label htmlFor="tenant-search">검색</Label>
        <Input id="tenant-search" value={query} onChange={(e) => setQuery(e.target.value)} />
      </div>
      <AsyncState
        loading={tenants.isLoading}
        error={tenants.error instanceof Error ? tenants.error.message : null}
        empty={!tenants.isLoading && (tenants.data?.items.length ?? 0) === 0}
        emptyTitle="테넌트가 없습니다. 아래에서 생성하세요."
        onRetry={() => void tenants.refetch()}
      >
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>id</TableHead>
              <TableHead>이름</TableHead>
              <TableHead>버전</TableHead>
              <TableHead>revision</TableHead>
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((t) => (
              <TableRow key={t.id}>
                <TableCell>
                  <Link className="underline" to={`/t/${t.id}`}>
                    {t.id}
                  </Link>
                </TableCell>
                <TableCell>{t.name}</TableCell>
                <TableCell>{t.ontology_version}</TableCell>
                <TableCell>{t.revision}</TableCell>
                <TableCell>
                  <Button variant="destructive" size="sm" onClick={() => setDeleteId(t.id)}>
                    삭제
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </AsyncState>
      <ConfirmDialog
        open={deleteId !== null}
        title="테넌트 삭제"
        description="스토어와 매핑도 함께 삭제됩니다."
        pending={remove.isPending}
        error={remove.error instanceof ApiError ? remove.error.message : null}
        onCancel={() => {
          setDeleteId(null)
          remove.reset()
        }}
        onConfirm={() => deleteId && remove.mutate(deleteId)}
      />
    </div>
  )
}
