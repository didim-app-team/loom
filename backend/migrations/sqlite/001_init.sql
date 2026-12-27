PRAGMA foreign_keys = ON;

CREATE TABLE tenants (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  ontology_version TEXT NOT NULL,
  revision INTEGER NOT NULL
);

CREATE TABLE ontologies (
  tenant_id TEXT PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
  ontology_version TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  revision INTEGER NOT NULL
);

CREATE TABLE stores (
  tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  id TEXT NOT NULL,
  kind TEXT NOT NULL,
  ontology_version TEXT NOT NULL,
  dsn_env TEXT,
  revision INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, id)
);

CREATE TABLE store_schema_snapshots (
  tenant_id TEXT NOT NULL,
  store_id TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  captured_at TEXT NOT NULL,
  PRIMARY KEY (tenant_id, store_id),
  FOREIGN KEY (tenant_id, store_id) REFERENCES stores(tenant_id, id) ON DELETE CASCADE
);

CREATE TABLE mappings (
  tenant_id TEXT NOT NULL,
  store_id TEXT NOT NULL,
  ontology_version TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  revision INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, store_id),
  FOREIGN KEY (tenant_id, store_id) REFERENCES stores(tenant_id, id) ON DELETE CASCADE
);
