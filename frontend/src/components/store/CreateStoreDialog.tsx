import { useState } from "react"
import { useForm, type UseFormRegister } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { z } from "zod"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import type { CreateStoreBody } from "@/api/types"
import { isVectorStoreKind, LIVE_STORE_KINDS, storeConnection, VECTOR_STORE_KINDS, type StoreKind } from "@/lib/storeKinds"
import { checkConnection, connectionBody, connectionShape, emptyConnection, type ConnectionValues } from "@/lib/storeConnection"
import { ConnectionFields } from "./ConnectionFields"

const schema = z
  .object({
    id: z.string().regex(/^[a-z][a-z0-9_]*$/, "스토어 id 규칙"),
    kind: z.enum(["neo4j", "memgraph", "puppygraph", "hydradb", "pgvector", "qdrant", "memory"]),
    ...connectionShape,
  })
  .superRefine((values, ctx) => checkConnection(values.kind, values, ctx))

export function CreateStoreDialog({
  open,
  pending,
  error,
  onOpenChange,
  onCreate,
}: {
  open: boolean
  pending?: boolean
  error?: string | null
  onOpenChange: (open: boolean) => void
  onCreate: (values: CreateStoreBody) => void
}) {
  const form = useForm({
    resolver: zodResolver(schema),
    defaultValues: { id: "", kind: "neo4j" as StoreKind, ...emptyConnection },
  })
  const [kind, setKind] = useState<StoreKind>("neo4j")
  const spec = storeConnection(kind)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>스토어 등록</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-3"
          onSubmit={form.handleSubmit((values) =>
            onCreate({
              id: values.id,
              kind: values.kind,
              ...connectionBody(values.kind, values),
            }),
          )}
        >
          <div className="space-y-1">
            <Label htmlFor="store-id">id</Label>
            <Input id="store-id" {...form.register("id")} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="store-kind">kind</Label>
            <select
              id="store-kind"
              className="h-8 w-full rounded-lg border px-2 text-sm"
              value={kind}
              onChange={(event) => {
                const next = event.target.value as StoreKind
                setKind(next)
                form.setValue("kind", next, { shouldValidate: true })
                form.clearErrors(["url", "user", "secret", "namespace", "embeddingUrl", "embeddingModel"])
              }}
            >
              <optgroup label="그래프">
                {LIVE_STORE_KINDS.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </optgroup>
              <optgroup label="벡터 검색">
                {VECTOR_STORE_KINDS.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </optgroup>
              <option value="memory">memory</option>
            </select>
          </div>
          {spec ? (
            <ConnectionFields
              spec={spec}
              register={form.register as unknown as UseFormRegister<ConnectionValues>}
              errors={form.formState.errors}
              embedding={isVectorStoreKind(kind) ? {} : undefined}
            />
          ) : (
            <p className="text-sm text-muted-foreground">memory는 테스트·로컬 fixture이며 접속 정보가 없습니다.</p>
          )}
          {form.formState.errors.id ? <p className="text-sm text-destructive">{form.formState.errors.id.message}</p> : null}
          {error ? <p className="text-sm text-destructive">{error}</p> : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              취소
            </Button>
            <Button type="submit" disabled={pending}>
              등록 확인
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
