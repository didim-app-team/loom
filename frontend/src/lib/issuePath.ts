export function parseIssuePath(path: string): string[] {
  return path
    .replace(/\[(\d+)\]/g, ".$1")
    .split(".")
    .filter(Boolean)
}

export function fieldId(path: string): string {
  return `field-${parseIssuePath(path).join("-")}`
}

export function fieldErrorId(path: string): string {
  return `${fieldId(path)}-error`
}

export function focusIssuePath(path: string) {
  const el = document.getElementById(fieldId(path))
  if (el instanceof HTMLElement) el.focus()
}

export function displayIssuePath(
  path: string,
  names?: { entities?: { name: string }[]; relationships?: { name: string }[] },
) {
  return path.replace(/^(entities|relationships)\[(\d+)\]/, (all, kind: "entities" | "relationships", index: string) => {
    const name = names?.[kind]?.[Number(index)]?.name
    return name ? `${kind}[${name}]` : all
  })
}
