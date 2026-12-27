export type Issue = {
  code: string
  path: string
  severity: string
  message: string
}

export type ApiErrorBody = {
  error: string
  message: string
  issues?: Issue[]
}

export class ApiError extends Error {
  status: number
  body: ApiErrorBody
  constructor(status: number, body: ApiErrorBody) {
    super(body.message)
    this.status = status
    this.body = body
  }
}

export function withIfMatch(revision?: number): Record<string, string> {
  if (revision === undefined) return {}
  return { "If-Match": `"${revision}"` }
}

async function parse(res: Response) {
  const text = await res.text()
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(path, init)
  const body = await parse(res)
  if (!res.ok) {
    const err = (body && typeof body === "object"
      ? body
      : { error: "internal", message: String(body ?? res.statusText) }) as ApiErrorBody
    throw new ApiError(res.status, err)
  }
  return body as T
}

export async function apiText(path: string, init: RequestInit = {}): Promise<string> {
  const res = await fetch(path, init)
  const text = await res.text()
  if (!res.ok) {
    let body: ApiErrorBody = { error: "internal", message: text }
    try {
      body = JSON.parse(text)
    } catch {
      /* keep text */
    }
    throw new ApiError(res.status, body)
  }
  return text
}
