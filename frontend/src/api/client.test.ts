import { http, HttpResponse } from "msw"
import { describe, expect, it } from "vitest"
import { api, ApiError, withIfMatch } from "./client"
import { server } from "@/test/handlers"

describe("api client", () => {
  it("attaches If-Match when revision is present and omits it otherwise", () => {
    expect(withIfMatch(3)).toEqual({ "If-Match": '"3"' })
    expect(withIfMatch(undefined)).toEqual({})
  })

  it("parses 400 issues, 409, 412, and non-JSON errors", async () => {
    const cases = [
      {
        status: 400,
        body: {
          error: "validation_failed",
          message: "bad",
          issues: [{ code: "missing_id_key", path: "entities[0].id_keys", severity: "error", message: "need key" }],
        },
      },
      { status: 409, body: { error: "conflict", message: "exists" } },
      { status: 412, body: { error: "precondition_failed", message: "mismatch" } },
    ]
    for (const item of cases) {
      server.use(http.get("/api/x", () => HttpResponse.json(item.body, { status: item.status })))
      await expect(api("/api/x")).rejects.toMatchObject({ status: item.status })
      try {
        await api("/api/x")
      } catch (err) {
        expect(err).toBeInstanceOf(ApiError)
        if (item.status === 400) {
          expect((err as ApiError).body.issues?.[0].path).toBe("entities[0].id_keys")
        }
      }
    }

    server.use(http.get("/api/x", () => new HttpResponse("boom", { status: 500 })))
    await expect(api("/api/x")).rejects.toMatchObject({ status: 500 })
  })
})
