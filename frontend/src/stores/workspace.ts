import { create } from "zustand"

type WorkspaceState = {
  sidebarOpen: boolean
  ontologyDirty: boolean
  mappingDirty: boolean
  setSidebarOpen: (open: boolean) => void
  setOntologyDirty: (dirty: boolean) => void
  setMappingDirty: (dirty: boolean) => void
}

export const useWorkspace = create<WorkspaceState>((set) => ({
  sidebarOpen: true,
  ontologyDirty: false,
  mappingDirty: false,
  setSidebarOpen: (sidebarOpen) => set({ sidebarOpen }),
  setOntologyDirty: (ontologyDirty) => set({ ontologyDirty }),
  setMappingDirty: (mappingDirty) => set({ mappingDirty }),
}))
