export function sanitizePropertyMap(map: Record<string, string>): Record<string, string> {
  const next: Record<string, string> = {}
  for (const [key, value] of Object.entries(map)) {
    if (value.trim()) next[key] = value.trim()
  }
  return next
}
