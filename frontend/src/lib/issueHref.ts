export function issueHref(tenantId: string, path: string, code: string) {
  const pin = /^stores\.([^.]+)/.exec(path)
  if (pin) return `/t/${tenantId}/stores/${pin[1]}`
  if (code === "coverage_miss" || path.startsWith("entities") || path.startsWith("relationships") || path === "ontology_version") {
    return `/t/${tenantId}/ontology`
  }
  return `/t/${tenantId}/stores`
}
