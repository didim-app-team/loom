import { BrowserRouter, Route, Routes } from "react-router-dom"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { AppShell } from "@/components/layout/AppShell"
import { MappingPage } from "@/routes/MappingPage"
import { OntologyPage } from "@/routes/OntologyPage"
import { StorePage } from "@/routes/StorePage"
import { StoresPage } from "@/routes/StoresPage"
import { TenantHomePage } from "@/routes/TenantHomePage"
import { TenantsPage } from "@/routes/TenantsPage"

const queryClient = new QueryClient()

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route element={<AppShell />}>
            <Route path="/" element={<TenantsPage />} />
            <Route path="/t/:tenantId" element={<TenantHomePage />} />
            <Route path="/t/:tenantId/ontology" element={<OntologyPage />} />
            <Route path="/t/:tenantId/stores" element={<StoresPage />} />
            <Route path="/t/:tenantId/stores/:storeId" element={<StorePage />} />
            <Route path="/t/:tenantId/stores/:storeId/mapping" element={<MappingPage />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  )
}
