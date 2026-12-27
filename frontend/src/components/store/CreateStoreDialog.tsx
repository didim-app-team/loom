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

const schema = z.object({
  id: z.string().regex(/^[a-z][a-z0-9_]*$/, "스토어 id 규칙"),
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
  onCreate: (id: string) => void
}) {
  const form = useForm({ resolver: zodResolver(schema), defaultValues: { id: "" } })
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>스토어 등록</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-3"
          onSubmit={form.handleSubmit((values) => onCreate(values.id))}
        >
          <div className="space-y-1">
            <Label htmlFor="store-id">id</Label>
            <Input id="store-id" {...form.register("id")} />
          </div>
          <p className="text-sm text-muted-foreground">kind는 memory로 고정됩니다.</p>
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
