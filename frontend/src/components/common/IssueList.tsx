import type { Issue } from "@/api/client"
import { displayIssuePath, fieldId, focusIssuePath } from "@/lib/issuePath"
import { Badge } from "@/components/ui/badge"

export function IssueList({
  issues,
  onIssueClick,
  names,
}: {
  issues: Issue[]
  onIssueClick?: (path: string) => void
  names?: { entities?: { name: string }[]; relationships?: { name: string }[] }
}) {
  if (issues.length === 0) return null
  return (
    <ul className="space-y-1">
      {issues.map((issue, i) => (
        <li key={`${issue.path}-${i}`}>
          <button
            type="button"
            className="text-left text-sm"
            id={`issue-${fieldId(issue.path)}-${i}`}
            onClick={() => {
              onIssueClick?.(issue.path)
              window.setTimeout(() => focusIssuePath(issue.path), 0)
            }}
          >
            <Badge variant={issue.severity === "error" ? "destructive" : "secondary"}>{issue.severity}</Badge>{" "}
            <span>{displayIssuePath(issue.path, names)}</span>: {issue.message}
          </button>
        </li>
      ))}
    </ul>
  )
}
