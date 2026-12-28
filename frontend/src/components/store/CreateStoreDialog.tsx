import { useState } from "react"
import { useForm } from "react-hook-form"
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
import { isLiveStoreKind, STORE_KINDS, type StoreKind } from "@/lib/storeKinds"

const schema = z
  .object({
    id: z.string().regex(/^[a-z][a-z0-9_]*$/, "스토어 id 규칙"),
    kind: z.enum(["neo4j", "memgraph", "puppygraph", "hydradb", "memory"]),
    dsn_env: z.string(),
  })
  .superRefine((values, ctx) => {
    if (!isLiveStoreKind(values.kind)) return
    if (!/^LOOM_STORE_[A-Z0-9_]+$/.test(values.dsn_env)) {
      ctx.addIssue({ code: "custom", path: ["dsn_env"], message: "dsn_env 규칙" })
    }
  })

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
  onCreate: (values: { id: string; kind: StoreKind; dsn_env?: string }) => void
}) {
  const form = useForm({
    resolver: zodResolver(schema),
    defaultValues: { id: "", kind: "neo4j" as StoreKind, dsn_env: "" },
  })
  const [kind, setKind] = useState<StoreKind>("neo4j")
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>스토어 등록</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-3"
          onSubmit={form.handleSubmit((values) =>
            onCreate({
              id: values.id,
              kind: values.kind,
              dsn_env: isLiveStoreKind(values.kind) ? values.dsn_env : undefined,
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
                if (!isLiveStoreKind(next)) form.clearErrors("dsn_env")
              }}
            >
              {STORE_KINDS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </div>
          {isLiveStoreKind(kind) ? (
            <div className="space-y-1">
              <Label htmlFor="store-dsn">dsn_env</Label>
              <Input id="store-dsn" placeholder="LOOM_STORE_NEO" {...form.register("dsn_env")} />
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">memory는 테스트·로컬 fixture이며 dsn_env가 없습니다.</p>
          )}
          {form.formState.errors.id ? <p className="text-sm text-destructive">{form.formState.errors.id.message}</p> : null}
          {form.formState.errors.dsn_env ? (
            <p className="text-sm text-destructive">{form.formState.errors.dsn_env.message}</p>
          ) : null}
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
