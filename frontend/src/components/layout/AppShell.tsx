import { NavLink, Outlet, useLocation, useParams } from "react-router-dom"
import { useTenants } from "@/api/queries"
import { useDocumentTitle } from "@/lib/useDocumentTitle"
import { useWorkspace } from "@/stores/workspace"
import { Badge } from "@/components/ui/badge"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb"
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

function crumbs(pathname: string, tenantId?: string) {
  const items: { href?: string; label: string }[] = [{ href: "/", label: "테넌트" }]
  if (!tenantId) return items
  items.push({ href: `/t/${tenantId}`, label: tenantId })
  if (pathname.endsWith("/ontology")) items.push({ label: "온톨로지" })
  else if (pathname.includes("/mapping")) items.push({ href: `/t/${tenantId}/stores`, label: "스토어" }, { label: "매핑" })
  else if (/\/stores\/[^/]+$/.test(pathname)) items.push({ href: `/t/${tenantId}/stores`, label: "스토어" }, { label: "상세" })
  else if (pathname.endsWith("/stores")) items.push({ label: "스토어" })
  else items[items.length - 1] = { label: tenantId }
  return items
}

function titleFor(pathname: string) {
  if (pathname.endsWith("/ontology")) return "온톨로지"
  if (pathname.includes("/mapping")) return "매핑"
  if (pathname.includes("/stores/")) return "스토어"
  if (pathname.endsWith("/stores")) return "스토어"
  if (pathname.startsWith("/t/")) return "테넌트 홈"
  return "테넌트"
}

export function AppShell() {
  const { tenantId } = useParams()
  const location = useLocation()
  const tenants = useTenants()
  const sidebarOpen = useWorkspace((s) => s.sidebarOpen)
  const setSidebarOpen = useWorkspace((s) => s.setSidebarOpen)
  const ontologyDirty = useWorkspace((s) => s.ontologyDirty)
  const mappingDirty = useWorkspace((s) => s.mappingDirty)
  useDocumentTitle(titleFor(location.pathname))
  const trail = crumbs(location.pathname, tenantId)

  return (
    <TooltipProvider>
      <SidebarProvider open={sidebarOpen} onOpenChange={setSidebarOpen}>
        <Sidebar>
          <SidebarHeader className="px-3 py-3 text-sm font-semibold">loom</SidebarHeader>
          <SidebarContent>
            <SidebarGroup>
              <SidebarGroupLabel>테넌트</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu>
                  <SidebarMenuItem>
                    <SidebarMenuButton render={<NavLink to="/" end />}>목록</SidebarMenuButton>
                  </SidebarMenuItem>
                  {(tenants.data?.items ?? []).map((t) => (
                    <SidebarMenuItem key={t.id}>
                      <SidebarMenuButton render={<NavLink to={`/t/${t.id}`} end />} isActive={tenantId === t.id}>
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
                      <SidebarMenuButton render={<NavLink to={`/t/${tenantId}`} end />}>홈</SidebarMenuButton>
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
            <Breadcrumb>
              <BreadcrumbList>
                {trail.map((item, i) => (
                  <span key={`${item.label}-${i}`} className="contents">
                    {i > 0 ? <BreadcrumbSeparator /> : null}
                    <BreadcrumbItem>
                      {item.href ? (
                        <BreadcrumbLink render={<NavLink to={item.href} />}>{item.label}</BreadcrumbLink>
                      ) : (
                        <BreadcrumbPage>{item.label}</BreadcrumbPage>
                      )}
                    </BreadcrumbItem>
                  </span>
                ))}
              </BreadcrumbList>
            </Breadcrumb>
            {ontologyDirty || mappingDirty ? <Badge variant="secondary">미저장</Badge> : null}
          </header>
          <main className="p-6">
            <Outlet />
          </main>
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
  )
}
