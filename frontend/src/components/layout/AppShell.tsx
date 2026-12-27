import { NavLink, Outlet, useParams } from "react-router-dom"
import { useQuery } from "@tanstack/react-query"
import { api } from "@/api/client"
import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarTrigger,
} from "@/components/ui/sidebar"
import { TooltipProvider } from "@/components/ui/tooltip"

type Tenant = { id: string; name: string }

export function AppShell() {
  const { tenantId } = useParams()
  const tenants = useQuery({
    queryKey: ["tenants"],
    queryFn: () => api<{ items: Tenant[] }>("/api/tenants"),
  })

  return (
    <TooltipProvider>
      <SidebarProvider>
        <Sidebar>
          <SidebarHeader className="px-3 py-3 text-sm font-semibold">loom</SidebarHeader>
          <SidebarContent>
            <SidebarGroup>
              <SidebarGroupLabel>테넌트</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu>
                  <SidebarMenuItem>
                    <SidebarMenuButton render={<NavLink to="/" />}>목록</SidebarMenuButton>
                  </SidebarMenuItem>
                  {(tenants.data?.items ?? []).map((t) => (
                    <SidebarMenuItem key={t.id}>
                      <SidebarMenuButton render={<NavLink to={`/t/${t.id}`} />} isActive={tenantId === t.id}>
                        {t.name}
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  ))}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
            {tenantId ? (
              <SidebarGroup>
                <SidebarGroupLabel>{tenantId}</SidebarGroupLabel>
                <SidebarGroupContent>
                  <SidebarMenu>
                    <SidebarMenuItem>
                      <SidebarMenuButton render={<NavLink to={`/t/${tenantId}`} />}>홈</SidebarMenuButton>
                    </SidebarMenuItem>
                    <SidebarMenuItem>
                      <SidebarMenuButton render={<NavLink to={`/t/${tenantId}/ontology`} />}>온톨로지</SidebarMenuButton>
                    </SidebarMenuItem>
                    <SidebarMenuItem>
                      <SidebarMenuButton render={<NavLink to={`/t/${tenantId}/stores`} />}>스토어</SidebarMenuButton>
                    </SidebarMenuItem>
                  </SidebarMenu>
                </SidebarGroupContent>
              </SidebarGroup>
            ) : null}
          </SidebarContent>
        </Sidebar>
        <SidebarInset>
          <header className="flex h-12 items-center gap-2 border-b px-4">
            <SidebarTrigger aria-label="사이드바 토글" />
            <span className="text-sm text-muted-foreground">온톨로지 편집</span>
          </header>
          <main className="p-6">
            <Outlet />
          </main>
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
  )
}
