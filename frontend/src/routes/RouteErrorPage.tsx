import { isRouteErrorResponse, useRouteError } from "react-router-dom"
import { Button } from "@/components/ui/button"

export function RouteErrorPage() {
  const error = useRouteError()
  const message = isRouteErrorResponse(error)
    ? error.statusText || "요청을 처리하지 못했습니다"
    : error instanceof Error
      ? error.message
      : "화면을 표시하지 못했습니다"
  return (
    <div className="space-y-3 p-6">
      <p className="text-destructive">{message}</p>
      <Button type="button" onClick={() => window.location.reload()}>
        다시 시도
      </Button>
    </div>
  )
}
