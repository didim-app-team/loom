import { QueryClient } from "@tanstack/react-query"
import { ApiError } from "@/api/client"

export function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        retry: (count, error) => {
          if (error instanceof ApiError && error.status < 500) return false
          return count < 2
        },
      },
      mutations: { retry: false },
    },
  })
}
