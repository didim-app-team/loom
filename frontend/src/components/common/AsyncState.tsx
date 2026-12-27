import type { ReactNode } from "react"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"

export function AsyncState({
  loading,
  error,
  empty,
  emptyTitle,
  emptyAction,
  onRetry,
  children,
}: {
  loading?: boolean
  error?: string | null
  empty?: boolean
  emptyTitle?: string
  emptyAction?: ReactNode
  onRetry?: () => void
  children: ReactNode
}) {
  if (loading) {
    return (
      <div className="space-y-3" role="status">
        <p>불러오는 중…</p>
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-24 w-full" />
      </div>
    )
  }
  if (error) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-destructive">{error}</p>
        {onRetry ? (
          <Button type="button" variant="outline" onClick={onRetry}>
            다시 시도
          </Button>
        ) : null}
      </div>
    )
  }
  if (empty) {
    return (
      <div className="space-y-3">
        <p className="text-muted-foreground">{emptyTitle ?? "항목이 없습니다."}</p>
        {emptyAction}
      </div>
    )
  }
  return <>{children}</>
}
