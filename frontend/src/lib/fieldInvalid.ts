import type { Issue } from "@/api/client"

export function fieldInvalid(issues: Issue[], path: string) {
  return issues.some((issue) => issue.path === path && issue.severity === "error")
}
