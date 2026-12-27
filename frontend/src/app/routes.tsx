import { AppShell } from "@/components/layout/AppShell"
import { RouteErrorPage } from "@/routes/RouteErrorPage"

export const appRoutes = [
  {
    path: "/",
    element: <AppShell />,
    errorElement: <RouteErrorPage />,
    hydrateFallbackElement: <p className="p-6">불러오는 중…</p>,
    children: [
      {
        index: true,
        lazy: async () => {
          const { TenantsPage } = await import("@/routes/TenantsPage")
          return { Component: TenantsPage }
        },
      },
      {
        path: "t/:tenantId",
        lazy: async () => {
          const { TenantHomePage } = await import("@/routes/TenantHomePage")
          return { Component: TenantHomePage }
        },
      },
      {
        path: "t/:tenantId/ontology",
        lazy: async () => {
          const { OntologyPage } = await import("@/routes/OntologyPage")
          return { Component: OntologyPage }
        },
      },
      {
        path: "t/:tenantId/stores",
        lazy: async () => {
          const { StoresPage } = await import("@/routes/StoresPage")
          return { Component: StoresPage }
        },
      },
      {
        path: "t/:tenantId/stores/:storeId",
        lazy: async () => {
          const { StorePage } = await import("@/routes/StorePage")
          return { Component: StorePage }
        },
      },
      {
        path: "t/:tenantId/stores/:storeId/mapping",
        lazy: async () => {
          const { MappingPage } = await import("@/routes/MappingPage")
          return { Component: MappingPage }
        },
      },
      {
        path: "*",
        lazy: async () => {
          const { NotFoundPage } = await import("@/routes/NotFoundPage")
          return { Component: NotFoundPage }
        },
      },
    ],
  },
]
