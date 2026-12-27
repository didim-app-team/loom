import { useState } from "react"
import { QueryClientProvider } from "@tanstack/react-query"
import { createBrowserRouter, RouterProvider } from "react-router-dom"
import { createQueryClient } from "@/app/queryClient"
import { appRoutes } from "@/app/routes"
import { ErrorBoundary } from "@/components/common/ErrorBoundary"
import { Toaster } from "@/components/ui/sonner"

const router = createBrowserRouter(appRoutes)

export default function App() {
  const [queryClient] = useState(createQueryClient)
  return (
    <QueryClientProvider client={queryClient}>
      <ErrorBoundary>
        <Toaster />
        <RouterProvider router={router} />
      </ErrorBoundary>
    </QueryClientProvider>
  )
}
