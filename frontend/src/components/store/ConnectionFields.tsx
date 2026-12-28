import type { ReactNode } from "react"
import type { FieldErrors, UseFormRegister } from "react-hook-form"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import type { ConnectionValues } from "@/lib/storeConnection"
import type { StoreConnectionSpec } from "@/lib/storeKinds"

function Field({ id, label, help, error, children }: { id: string; label: string; help?: string; error?: string; children: ReactNode }) {
  return (
    <div className="space-y-1">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {error ? <p className="text-xs text-destructive">{error}</p> : help ? <p className="text-xs text-muted-foreground">{help}</p> : null}
    </div>
  )
}

export function ConnectionFields({
  spec,
  register,
  errors,
  secretSet,
}: {
  spec: StoreConnectionSpec
  register: UseFormRegister<ConnectionValues>
  errors: FieldErrors<ConnectionValues>
  secretSet?: boolean
}) {
  const { url, user, secret, namespace } = spec
  return (
    <>
      <Field id="store-url" label="접속 주소" error={errors.url?.message}>
        <Input id="store-url" placeholder={url.example} autoComplete="off" {...register("url")} />
      </Field>
      {user ? (
        <Field id="store-user" label={user.label} help={user.required ? undefined : "선택입니다."} error={errors.user?.message}>
          <Input id="store-user" placeholder={user.example} autoComplete="off" {...register("user")} />
        </Field>
      ) : null}
      <Field
        id="store-secret"
        label={secret.label}
        help={secretSet ? "비우면 저장된 값을 유지합니다." : secret.required ? undefined : "선택입니다."}
        error={errors.secret?.message}
      >
        <Input id="store-secret" type="password" autoComplete="new-password" {...register("secret")} />
      </Field>
      {secretSet && !secret.required ? (
        <label className="flex items-center gap-2 text-xs">
          <input type="checkbox" {...register("clearSecret")} />
          저장된 {secret.label} 지우기
        </label>
      ) : null}
      <Field
        id="store-namespace"
        label={namespace.label}
        help={namespace.required ? undefined : "비우면 DB 기본값을 씁니다."}
        error={errors.namespace?.message}
      >
        <Input id="store-namespace" placeholder={namespace.example} autoComplete="off" {...register("namespace")} />
      </Field>
    </>
  )
}
