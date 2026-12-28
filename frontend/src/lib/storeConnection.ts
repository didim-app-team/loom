import { z } from "zod"
import type { StoreConnection, StoreConnectionBody, StoreEmbedding } from "@/api/types"
import { isVectorStoreKind, storeConnection } from "@/lib/storeKinds"

export const connectionShape = {
  url: z.string(),
  user: z.string(),
  secret: z.string(),
  namespace: z.string(),
  clearSecret: z.boolean(),
  embeddingUrl: z.string(),
  embeddingModel: z.string(),
  embeddingSecret: z.string(),
  clearEmbeddingSecret: z.boolean(),
}

export type ConnectionValues = {
  url: string
  user: string
  secret: string
  namespace: string
  clearSecret: boolean
  embeddingUrl: string
  embeddingModel: string
  embeddingSecret: string
  clearEmbeddingSecret: boolean
}

export const emptyConnection: ConnectionValues = { url: "", user: "", secret: "", namespace: "", clearSecret: false,
  embeddingUrl: "",
  embeddingModel: "",
  embeddingSecret: "",
  clearEmbeddingSecret: false,
}

function urlOk(raw: string, schemes: string[]) {
  try {
    const url = new URL(raw)
    return schemes.includes(url.protocol.slice(0, -1)) && url.hostname !== "" && !url.username && !url.password
  } catch {
    return false
  }
}

export function checkConnection(kind: string, values: ConnectionValues, ctx: z.RefinementCtx, current?: StoreConnection, embedding?: StoreEmbedding) {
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
  if (isVectorStoreKind(kind) && (values.embeddingUrl || values.embeddingModel)) {
    if (!urlOk(values.embeddingUrl, ["http", "https"])) fail("embeddingUrl", "임베딩 주소 규칙")
    if (!values.embeddingModel.trim()) fail("embeddingModel", "임베딩 모델 필수")
    const kept = embedding?.secret_set && !values.clearEmbeddingSecret && !values.embeddingSecret
    if (kept && embedding.url !== values.embeddingUrl) fail("embeddingSecret", "임베딩 주소를 바꾸면 임베딩 API 키 입력이 필요합니다")
  }
}

export function connectionBody(kind: string, values: ConnectionValues, embedding?: StoreEmbedding): StoreConnectionBody {
  const spec = storeConnection(kind)
  if (!spec) return {}
  return {
    connection: {
      url: values.url,
      user: spec.user && values.user ? values.user : undefined,
      secret: values.clearSecret ? "" : values.secret || undefined,
    },
    namespace: values.namespace || undefined,
    embedding:
      !isVectorStoreKind(kind)
        ? undefined
        : values.embeddingUrl || values.embeddingModel
          ? {
              url: values.embeddingUrl,
              model: values.embeddingModel.trim(),
              secret: values.clearEmbeddingSecret ? "" : values.embeddingSecret || undefined,
            }
          : embedding
            ? null
            : undefined,
  }
}
