import { Component, type ReactNode } from "react"
import { Button } from "@/components/ui/button"

export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  render() {
    if (this.state.error) {
      return (
        <div className="space-y-3 p-6">
          <p className="text-destructive">화면을 표시하지 못했습니다.</p>
          <Button type="button" onClick={() => this.setState({ error: null })}>
            다시 시도
          </Button>
        </div>
      )
    }
    return this.props.children
  }
}
