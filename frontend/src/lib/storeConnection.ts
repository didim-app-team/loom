import { z } from "zod"
import type { StoreConnection, StoreConnectionBody } from "@/api/types"
import { storeConnection } from "@/lib/storeKinds"

export const connectionShape = {
  url: z.string(),
  user: z.string(),
  secret: z.string(),
  namespace: z.string(),
  clearSecret: z.boolean(),
}

export type ConnectionValues = { url: string; user: string; secret: string; namespace: string; clearSecret: boolean }

export const emptyConnection: ConnectionValues = { url: "", user: "", secret: "", namespace: "", clearSecret: false }

function urlOk(raw: string, schemes: string[]) {
  try {
    const url = new URL(raw)
    return schemes.includes(url.protocol.slice(0, -1)) && url.hostname !== "" && !url.username && !url.password
  } catch {
    return false
  }
}

export function checkConnection(kind: string, values: ConnectionValues, ctx: z.RefinementCtx, current?: StoreConnection) {
  const spec = storeConnection(kind)
  if (!spec) return
  const fail = (path: keyof ConnectionValues, message: string) => ctx.addIssue({ code: "custom", path: [path], message })
  if (!urlOk(values.url, spec.url.schemes)) fail("url", "접속 주소 규칙")
  if (spec.user?.required && !values.user) fail("user", `${spec.user.label} 필수`)
  if (!values.secret) {
    const kept = Boolean(current?.secret_set) && !values.clearSecret
    const moved = current && (current.url !== values.url || (current.user ?? "") !== (spec.user ? values.user : ""))
    if (kept && moved) fail("secret", `주소나 사용자명을 바꾸면 ${spec.secret.label} 입력이 필요합니다`)
    else if (spec.secret.required && !kept) fail("secret", `${spec.secret.label} 필수`)
  }
  const ns = spec.namespace
  if ((ns.required || values.namespace) && !/^[A-Za-z0-9_][A-Za-z0-9_.-]{0,254}$/.test(values.namespace)) {
    fail("namespace", `${ns.label} 규칙`)
  }
}

export function connectionBody(kind: string, values: ConnectionValues): StoreConnectionBody {
  const spec = storeConnection(kind)
  if (!spec) return {}
  return {
    connection: {
      url: values.url,
      user: spec.user && values.user ? values.user : undefined,
      secret: values.clearSecret ? "" : values.secret || undefined,
    },
    namespace: values.namespace || undefined,
  }
}
