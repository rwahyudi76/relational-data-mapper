import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';
import type { Workspace } from '@/types/user';
import api from '@/lib/api';

interface WorkspaceState {
  workspaces: Workspace[];
  currentWorkspace: Workspace | null;
  isLoading: boolean;

  fetchWorkspaces: () => Promise<void>;
  setCurrentWorkspace: (workspace: Workspace) => void;
  createWorkspace: (name: string, description?: string) => Promise<Workspace>;
  deleteWorkspace: (id: string) => Promise<void>;
}

export const useWorkspaceStore = create<WorkspaceState>()(
  persist(
    (set, get) => ({
      workspaces: [],
      currentWorkspace: null,
      isLoading: false,

      fetchWorkspaces: async () => {
        set({ isLoading: true });
        try {
          const { data } = await api.get<Workspace[]>('/workspaces');
          set({ workspaces: data, isLoading: false });

          // Auto-select first workspace if none selected
          if (!get().currentWorkspace && data.length > 0) {
            set({ currentWorkspace: data[0] });
          }
        } catch {
          set({ isLoading: false });
        }
      },

      setCurrentWorkspace: (workspace: Workspace) => {
        set({ currentWorkspace: workspace });
      },

      createWorkspace: async (name: string, description?: string) => {
        const { data } = await api.post<Workspace>('/workspaces', { name, description });
        set((state) => ({
          workspaces: [...state.workspaces, data],
          currentWorkspace: data,
        }));
        return data;
      },

      deleteWorkspace: async (id: string) => {
        await api.delete(`/workspaces/${id}`);
        set((state) => {
          const filtered = state.workspaces.filter((w) => w.id !== id);
          return {
            workspaces: filtered,
            currentWorkspace:
              state.currentWorkspace?.id === id ? (filtered[0] ?? null) : state.currentWorkspace,
          };
        });
      },
    }),
    {
      name: 'rdm-workspace',
      storage: createJSONStorage(() =>
        typeof window !== 'undefined' ? localStorage : {
          getItem: () => null,
          setItem: () => {},
          removeItem: () => {},
        },
      ),
      partialize: (state) => ({
        currentWorkspace: state.currentWorkspace,
      }),
    },
  ),
);
