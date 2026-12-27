import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { endpoints } from "@/api/endpoints"
import { queryKeys } from "@/api/queryKeys"
import type { Mapping } from "@/schemas/mapping"
import type { Ontology } from "@/schemas/ontology"

export function useTenants() {
  return useQuery({ queryKey: queryKeys.tenants, queryFn: endpoints.listTenants })
}

export function useTenant(tid?: string) {
  return useQuery({
    queryKey: queryKeys.tenant(tid ?? ""),
    queryFn: () => endpoints.getTenant(tid!),
    enabled: Boolean(tid),
  })
}

export function useOntology(tid?: string) {
  return useQuery({
    queryKey: queryKeys.ontology(tid ?? ""),
    queryFn: () => endpoints.getOntology(tid!),
    enabled: Boolean(tid),
  })
}

export function useStores(tid?: string) {
  return useQuery({
    queryKey: queryKeys.stores(tid ?? ""),
    queryFn: () => endpoints.listStores(tid!),
    enabled: Boolean(tid),
  })
}

export function useStore(tid?: string, sid?: string) {
  return useQuery({
    queryKey: queryKeys.store(tid ?? "", sid ?? ""),
    queryFn: () => endpoints.getStore(tid!, sid!),
    enabled: Boolean(tid && sid),
  })
}

export function useSchema(tid?: string, sid?: string) {
  return useQuery({
    queryKey: queryKeys.schema(tid ?? "", sid ?? ""),
    queryFn: () => endpoints.getSchema(tid!, sid!),
    enabled: Boolean(tid && sid),
    retry: false,
  })
}

export function useMapping(tid?: string, sid?: string) {
  return useQuery({
    queryKey: queryKeys.mapping(tid ?? "", sid ?? ""),
    queryFn: () => endpoints.getMapping(tid!, sid!),
    enabled: Boolean(tid && sid),
    retry: false,
  })
}

export function useIngestSpec(tid?: string, sid?: string) {
  return useQuery({
    queryKey: queryKeys.ingestSpec(tid ?? "", sid ?? ""),
    queryFn: () => endpoints.getIngestSpec(tid!, sid!),
    enabled: Boolean(tid && sid),
    retry: false,
  })
}

export function useInvalidateTenant(tid: string) {
  const qc = useQueryClient()
  return {
    tenants: () => qc.invalidateQueries({ queryKey: queryKeys.tenants }),
    tenant: () => qc.invalidateQueries({ queryKey: queryKeys.tenant(tid) }),
    ontology: () => qc.invalidateQueries({ queryKey: queryKeys.ontology(tid) }),
    stores: () => qc.invalidateQueries({ queryKey: queryKeys.stores(tid) }),
    store: (sid: string) => qc.invalidateQueries({ queryKey: queryKeys.store(tid, sid) }),
    mappingBundle: (sid: string) => {
      void qc.invalidateQueries({ queryKey: queryKeys.mapping(tid, sid) })
      void qc.invalidateQueries({ queryKey: queryKeys.store(tid, sid) })
      void qc.invalidateQueries({ queryKey: queryKeys.stores(tid) })
      void qc.invalidateQueries({ queryKey: queryKeys.ingestSpec(tid, sid) })
    },
  }
}

export function useSaveOntology(tid: string) {
  return useMutation({
    mutationFn: ({ doc, revision }: { doc: Ontology; revision: number }) =>
      endpoints.putOntology(tid, doc, revision),
  })
}

export function useSaveMapping(tid: string, sid: string) {
  return useMutation({
    mutationFn: ({ mapping, revision }: { mapping: Mapping; revision?: number }) =>
      endpoints.putMapping(tid, sid, mapping, revision),
  })
}
