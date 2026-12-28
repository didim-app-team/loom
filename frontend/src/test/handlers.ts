import { http, HttpResponse } from "msw"
import { setupServer } from "msw/node"
import type { Mapping } from "@/schemas/mapping"
import type { Ontology } from "@/schemas/ontology"
import { db, schemaKey } from "@/test/db"
import type { CreateStoreBody, StoreConnectionBody } from "@/api/types"

function notFound(message: string) {
  return HttpResponse.json({ error: "not_found", message }, { status: 404 })
}

function conflict(error: string, message: string) {
  return HttpResponse.json({ error, message }, { status: 409 })
}

function parseIfMatch(request: Request) {
  const raw = request.headers.get("If-Match")
  if (!raw) return null
  return Number(raw.replaceAll('"', ""))
}

export const handlers = [
  http.get("/api/tenants", () => HttpResponse.json({ items: db.tenants })),
  http.post("/api/tenants", async ({ request }) => {
    const body = (await request.json()) as { id: string; name: string }
    if (db.tenants.some((t) => t.id === body.id)) return conflict("conflict", "tenant already exists")
    const tenant = { id: body.id, name: body.name, ontology_version: "0.1.0", revision: 1 }
    db.tenants.push(tenant)
    db.ontologies[tenant.id] = {
      ontology_version: "0.1.0",
      entities: [],
      relationships: [],
      revision: 1,
    }
    return HttpResponse.json(tenant, { status: 201 })
  }),
  http.get("/api/tenants/:tid", ({ params }) => {
    const tenant = db.tenants.find((t) => t.id === params.tid)
    return tenant ? HttpResponse.json(tenant) : notFound("tenant not found")
  }),
  http.put("/api/tenants/:tid", async ({ params, request }) => {
    const tenant = db.tenants.find((t) => t.id === params.tid)
    if (!tenant) return notFound("tenant not found")
    const body = (await request.json()) as { name: string }
    tenant.name = body.name
    return HttpResponse.json(tenant)
  }),
  http.delete("/api/tenants/:tid", ({ params }) => {
    if (db.deleteTenantError) {
      return HttpResponse.json({ error: "internal", message: db.deleteTenantError }, { status: 500 })
    }
    const before = db.tenants.length
    db.tenants = db.tenants.filter((t) => t.id !== params.tid)
    return db.tenants.length === before ? notFound("tenant not found") : new HttpResponse(null, { status: 204 })
  }),
  http.get("/api/tenants/:tid/ontology", ({ params }) => {
    const doc = db.ontologies[String(params.tid)]
    return doc ? HttpResponse.json(doc) : notFound("ontology not found")
  }),
  http.put("/api/tenants/:tid/ontology", async ({ params, request }) => {
    const tid = String(params.tid)
    const current = db.ontologies[tid]
    const tenant = db.tenants.find((t) => t.id === tid)
    if (!current || !tenant) return notFound("ontology not found")
    if (db.nextOntologyPut === "412") {
      db.nextOntologyPut = null
      current.revision += 1
      return HttpResponse.json({ error: "precondition_failed", message: "If-Match revision mismatch" }, { status: 412 })
    }
    if (db.ontologyPutIssues) {
      const issues = db.ontologyPutIssues
      db.ontologyPutIssues = null
      return HttpResponse.json({ error: "validation_failed", message: "1 validation issues", issues }, { status: 400 })
    }
    const expected = parseIfMatch(request)
    if (expected !== current.revision) {
      return HttpResponse.json({ error: "precondition_failed", message: "If-Match revision mismatch" }, { status: 412 })
    }
    const next = (await request.json()) as Ontology
    current.ontology_version = next.ontology_version
    current.entities = next.entities
    current.relationships = next.relationships
    current.revision += 1
    tenant.ontology_version = next.ontology_version
    tenant.revision += 1
    return HttpResponse.json(current)
  }),
  http.get("/api/tenants/:tid/ontology.yaml", ({ params }) => {
    const doc = db.ontologies[String(params.tid)]
    if (!doc) return notFound("ontology not found")
    return new HttpResponse(`ontology_version: ${doc.ontology_version}\n`, {
      headers: { "content-type": "text/yaml" },
    })
  }),
  http.put("/api/tenants/:tid/ontology.yaml", async ({ params, request }) => {
    if (db.yamlPutIssues) {
      const issues = db.yamlPutIssues
      db.yamlPutIssues = null
      return HttpResponse.json(
        { error: "validation_failed", message: "1 validation issues", issues },
        { status: 400 },
      )
    }
    const tid = String(params.tid)
    const current = db.ontologies[tid]
    const tenant = db.tenants.find((t) => t.id === tid)
    if (!current || !tenant) return notFound("ontology not found")
    const expected = parseIfMatch(request)
    if (expected !== current.revision) {
      return HttpResponse.json({ error: "precondition_failed", message: "If-Match revision mismatch" }, { status: 412 })
    }
    const text = await request.text()
    const version = /ontology_version:\s*([^\n]+)/.exec(text)?.[1]?.trim() ?? current.ontology_version
    current.ontology_version = version
    current.revision += 1
    tenant.ontology_version = version
    return HttpResponse.json(current)
  }),
  http.post("/api/tenants/:tid/validate", async ({ params, request }) => {
    if (!db.tenants.some((t) => t.id === params.tid)) return notFound("tenant not found")
    if (db.validateIssues) {
      const issues = db.validateIssues
      return HttpResponse.json({ ok: issues.every((i) => i.severity !== "error"), issues })
    }
    const text = await request.text()
    const body = text ? (JSON.parse(text) as { ontology?: Ontology; mappings?: { store_id: string; mapping: Mapping }[] }) : {}
    const issues = []
    if (body.ontology && !body.ontology.ontology_version) {
      issues.push({
        code: "invalid_name",
        path: "ontology_version",
        severity: "error",
        message: "ontology_version is required",
      })
    }
    return HttpResponse.json({ ok: issues.length === 0, issues })
  }),
  http.get("/api/tenants/:tid/stores", ({ params }) => {
    return HttpResponse.json({ items: db.stores.filter((s) => s.tenant_id === params.tid) })
  }),
  http.post("/api/tenants/:tid/stores", async ({ params, request }) => {
    const body = (await request.json()) as CreateStoreBody
    const tenant = db.tenants.find((t) => t.id === params.tid)
    if (!tenant) return notFound("tenant not found")
    const store = {
      id: body.id,
      tenant_id: tenant.id,
      kind: body.kind,
      ontology_version: tenant.ontology_version,
      connection: body.connection
        ? { url: body.connection.url, user: body.connection.user, secret_set: Boolean(body.connection.secret) }
        : undefined,
      namespace: body.namespace,
      embedding: body.embedding
        ? { url: body.embedding.url, model: body.embedding.model, secret_set: Boolean(body.embedding.secret) }
        : undefined,
      revision: 1,
    }
    db.stores.push(store)
    return HttpResponse.json(store, { status: 201 })
  }),
  http.get("/api/tenants/:tid/stores/:sid", ({ params }) => {
    const store = db.stores.find((s) => s.tenant_id === params.tid && s.id === params.sid)
    return store ? HttpResponse.json(store) : notFound("store not found")
  }),
  http.put("/api/tenants/:tid/stores/:sid", async ({ params, request }) => {
    const store = db.stores.find((s) => s.tenant_id === params.tid && s.id === params.sid)
    const tenant = db.tenants.find((t) => t.id === params.tid)
    if (!store || !tenant) return notFound("store not found")
    const body = (await request.json()) as { ontology_version: string }
    store.ontology_version = body.ontology_version
    store.revision += 1
    return HttpResponse.json(store)
  }),
  http.put("/api/tenants/:tid/stores/:sid/connection", async ({ params, request }) => {
    const store = db.stores.find((s) => s.tenant_id === params.tid && s.id === params.sid)
    if (!store) return notFound("store not found")
    if (parseIfMatch(request) !== store.revision) {
      return HttpResponse.json({ error: "precondition_failed", message: "revision mismatch" }, { status: 412 })
    }
    const body = (await request.json()) as StoreConnectionBody
    const next = body.connection!
    const prev = store.connection
    if (prev?.url !== next.url || prev?.user !== next.user || store.namespace !== body.namespace) {
      delete db.schemas[schemaKey(store.tenant_id, store.id)]
    }
    store.connection = {
      url: next.url,
      user: next.user,
      secret_set: next.secret === undefined ? Boolean(prev?.secret_set) : next.secret !== "",
    }
    store.namespace = body.namespace
    if (body.embedding === null) store.embedding = undefined
    else if (body.embedding) {
      const { url, model, secret } = body.embedding
      store.embedding = { url, model, secret_set: secret === undefined ? Boolean(store.embedding?.secret_set) : secret !== "" }
    }
    store.revision += 1
    return HttpResponse.json(store)
  }),
  http.delete("/api/tenants/:tid/stores/:sid", ({ params }) => {
    const before = db.stores.length
    db.stores = db.stores.filter((s) => !(s.tenant_id === params.tid && s.id === params.sid))
    return db.stores.length === before ? notFound("store not found") : new HttpResponse(null, { status: 204 })
  }),
  http.post("/api/tenants/:tid/stores/:sid/introspect", ({ params }) => {
    const key = schemaKey(String(params.tid), String(params.sid))
    const schema = db.schemas[key] ?? {
      store_id: String(params.sid),
      captured_at: "2026-12-27T00:00:00Z",
      labels: [],
      relationship_types: [],
    }
    db.schemas[key] = schema
    return HttpResponse.json(schema)
  }),
  http.get("/api/tenants/:tid/stores/:sid/schema", ({ params }) => {
    const schema = db.schemas[schemaKey(String(params.tid), String(params.sid))]
    return schema ? HttpResponse.json(schema) : notFound("schema snapshot not found")
  }),
  http.get("/api/tenants/:tid/stores/:sid/mapping", ({ params }) => {
    const mapping = db.mappings[schemaKey(String(params.tid), String(params.sid))]
    return mapping ? HttpResponse.json(mapping) : notFound("mapping not found")
  }),
  http.put("/api/tenants/:tid/stores/:sid/mapping", async ({ params, request }) => {
    const tid = String(params.tid)
    const sid = String(params.sid)
    const key = schemaKey(tid, sid)
    const store = db.stores.find((s) => s.tenant_id === tid && s.id === sid)
    const tenant = db.tenants.find((t) => t.id === tid)
    if (!store || !tenant) return notFound("store not found")
    if (db.nextMappingPut === "412") {
      db.nextMappingPut = null
      const existing = db.mappings[key]
      if (existing) existing.revision += 1
      return HttpResponse.json({ error: "precondition_failed", message: "If-Match revision mismatch" }, { status: 412 })
    }
    const mapping = (await request.json()) as Mapping
    const existing = db.mappings[key]
    if (existing) {
      const expected = parseIfMatch(request)
      if (expected !== existing.revision) {
        return HttpResponse.json({ error: "precondition_failed", message: "If-Match revision mismatch" }, { status: 412 })
      }
    }
    const saved = { ...mapping, store_id: sid, revision: (existing?.revision ?? 0) + 1 }
    db.mappings[key] = saved
    store.ontology_version = tenant.ontology_version
    store.revision += 1
    return HttpResponse.json({ ...saved, issues: [], store })
  }),
  http.delete("/api/tenants/:tid/stores/:sid/mapping", ({ params }) => {
    const key = schemaKey(String(params.tid), String(params.sid))
    if (!db.mappings[key]) return notFound("mapping not found")
    delete db.mappings[key]
    return new HttpResponse(null, { status: 204 })
  }),
  http.get("/api/tenants/:tid/stores/:sid/ingest-spec", ({ params }) => {
    const tid = String(params.tid)
    const sid = String(params.sid)
    const tenant = db.tenants.find((t) => t.id === tid)
    const store = db.stores.find((s) => s.tenant_id === tid && s.id === sid)
    const mapping = db.mappings[schemaKey(tid, sid)]
    if (!tenant || !store) return notFound("store not found")
    if (!mapping) return conflict("conflict", "mapping required for ingest-spec")
    if (store.ontology_version !== tenant.ontology_version) {
      return conflict("ontology_version_mismatch", "store pin does not match tenant ontology_version")
    }
    const ontology = db.ontologies[tid]
    for (const entity of ontology?.entities ?? []) {
      const mapped = mapping.entities.find((e) => e.name === entity.name)
      for (const prop of entity.properties.filter((p) => p.required)) {
        if (!mapped?.property_map[prop.name]) {
          return conflict("conflict", "required properties missing from property_map")
        }
      }
    }
    return HttpResponse.json({ tenant_id: tid, store_id: sid, ontology_version: tenant.ontology_version })
  }),
]

export const server = setupServer(...handlers)
