import type { ReactElement } from "react"
import { QueryClientProvider } from "@tanstack/react-query"
import { render } from "@testing-library/react"
import { createMemoryRouter, RouterProvider } from "react-router-dom"
import { createQueryClient } from "@/app/queryClient"
import { appRoutes } from "@/app/routes"

export function renderApp(path = "/") {
  const client = createQueryClient()
  const router = createMemoryRouter(appRoutes, { initialEntries: [path] })
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

export function renderWithProviders(ui: ReactElement, path = "/") {
  const client = createQueryClient()
  const router = createMemoryRouter([{ path: "*", element: ui }], { initialEntries: [path] })
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}
