import { Link } from "react-router-dom"
import { Button } from "@/components/ui/button"

export function NotFoundPage() {
  return (
    <div className="space-y-3">
      <h1 className="text-2xl font-semibold">페이지를 찾을 수 없습니다</h1>
      <Button nativeButton={false} render={<Link to="/" />}>
        테넌트 목록
      </Button>
    </div>
  )
}
