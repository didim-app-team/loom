import { useForm } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { z } from "zod"
import type { Store, StoreConnectionBody } from "@/api/types"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { checkConnection, connectionBody, connectionShape, emptyConnection } from "@/lib/storeConnection"
import { isVectorStoreKind, type StoreConnectionSpec } from "@/lib/storeKinds"
import { ConnectionFields } from "./ConnectionFields"

export function EditConnectionDialog({
  store,
  spec,
  pending,
  error,
  onClose,
  onSave,
}: {
  store: Store
  spec: StoreConnectionSpec
  pending?: boolean
  error?: string | null
  onClose: () => void
  onSave: (body: StoreConnectionBody) => void
}) {
  const current = store.connection
  const schema = z.object(connectionShape).superRefine((values, ctx) => checkConnection(store.kind, values, ctx, current, store.embedding))
  const form = useForm({
    resolver: zodResolver(schema),
    defaultValues: {
      ...emptyConnection,
      url: current?.url ?? "",
      user: current?.user ?? "",
      namespace: store.namespace ?? "",
      embeddingUrl: store.embedding?.url ?? "",
      embeddingModel: store.embedding?.model ?? "",
    },
  })
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>접속 수정</DialogTitle>
        </DialogHeader>
        <form className="space-y-3" onSubmit={form.handleSubmit((values) => onSave(connectionBody(store.kind, values, store.embedding)))}>
          <ConnectionFields spec={spec} register={form.register} errors={form.formState.errors} secretSet={current?.secret_set} embedding={isVectorStoreKind(store.kind) ? { secretSet: store.embedding?.secret_set } : undefined} />
          <p className="text-xs text-muted-foreground">접속 대상이 바뀌면 스키마 스냅샷을 지웁니다. 매핑은 유지합니다.</p>
          {error ? <p className="text-sm text-destructive">{error}</p> : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              취소
            </Button>
            <Button type="submit" disabled={pending}>
              수정 저장
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
