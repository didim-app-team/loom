import type { Issue } from "@/api/client"
import { fieldId, focusIssuePath } from "@/lib/issuePath"
import { Badge } from "@/components/ui/badge"

export function IssueList({ issues }: { issues: Issue[] }) {
  if (issues.length === 0) return null
  return (
    <ul className="space-y-1">
      {issues.map((issue, i) => (
        <li key={`${issue.path}-${i}`}>
          <button
            type="button"
            className="text-left text-sm"
            id={`issue-${fieldId(issue.path)}-${i}`}
            onClick={() => focusIssuePath(issue.path)}
          >
            <Badge variant={issue.severity === "error" ? "destructive" : "secondary"}>{issue.severity}</Badge>{" "}
            <span>{issue.path}</span>: {issue.message}
          </button>
        </li>
      ))}
    </ul>
  )
}
