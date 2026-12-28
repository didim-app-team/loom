import { useState } from "react"
import { Link, useParams } from "react-router-dom"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { endpoints } from "@/api/endpoints"
import { queryKeys } from "@/api/queryKeys"
import { useStores, useTenant } from "@/api/queries"
import { ApiError } from "@/api/client"
import type { CreateStoreBody } from "@/api/types"
import { AsyncState } from "@/components/common/AsyncState"
import { ConfirmDialog } from "@/components/common/ConfirmDialog"
import { PageHeader } from "@/components/common/PageHeader"
import { CreateStoreDialog } from "@/components/store/CreateStoreDialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

export function StoresPage() {
  const { tenantId = "" } = useParams()
  const qc = useQueryClient()
  const tenant = useTenant(tenantId)
  const stores = useStores(tenantId)
  const [createOpen, setCreateOpen] = useState(false)
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const create = useMutation({
    mutationFn: (body: CreateStoreBody) => endpoints.createStore(tenantId, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.stores(tenantId) })
      setCreateOpen(false)
    },
  })
  const remove = useMutation({
    mutationFn: (sid: string) => endpoints.deleteStore(tenantId, sid),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.stores(tenantId) })
      setDeleteId(null)
    },
  })

  return (
    <div className="space-y-6">
      <PageHeader
        title="스토어"
        actions={
          <Button type="button" onClick={() => setCreateOpen(true)}>
            등록
          </Button>
        }
      />
      <AsyncState
        loading={stores.isLoading}
        error={stores.error instanceof Error ? stores.error.message : null}
        empty={!stores.isLoading && (stores.data?.items.length ?? 0) === 0}
        emptyTitle="스토어가 없습니다. 스토어를 등록하세요."
        emptyAction={
          <Button type="button" onClick={() => setCreateOpen(true)}>
            등록
          </Button>
        }
        onRetry={() => void stores.refetch()}
      >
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
            {(stores.data?.items ?? []).map((s) => {
              const mismatch = tenant.data && s.ontology_version !== tenant.data.ontology_version
              return (
                <TableRow key={s.id}>
                  <TableCell>
                    <Link className="underline" to={`/t/${tenantId}/stores/${s.id}`}>
                      {s.id}
                    </Link>
                  </TableCell>
                  <TableCell>{s.kind}</TableCell>
                  <TableCell>
                    {s.ontology_version}{" "}
                    {mismatch ? <Badge variant="destructive">핀 불일치</Badge> : <Badge variant="secondary">핀 일치</Badge>}
                  </TableCell>
                  <TableCell className="space-x-2">
                    <Button
                      size="sm"
                      variant="outline"
                      nativeButton={false}
                      render={<Link to={`/t/${tenantId}/stores/${s.id}/mapping`} />}
                    >
                      매핑
                    </Button>
                    <Button variant="destructive" size="sm" onClick={() => setDeleteId(s.id)}>
                      삭제
                    </Button>
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      </AsyncState>
      <CreateStoreDialog
        open={createOpen}
        pending={create.isPending}
        error={create.error instanceof ApiError ? (create.error.body.issues?.[0]?.message ?? create.error.message) : null}
        onOpenChange={setCreateOpen}
        onCreate={(values) => create.mutate(values)}
      />
      <ConfirmDialog
        open={deleteId !== null}
        title="스토어 삭제"
        description="스냅샷과 매핑도 함께 삭제됩니다."
        pending={remove.isPending}
        error={remove.error instanceof ApiError ? remove.error.message : null}
        onCancel={() => setDeleteId(null)}
        onConfirm={() => deleteId && remove.mutate(deleteId)}
      />
    </div>
  )
}
