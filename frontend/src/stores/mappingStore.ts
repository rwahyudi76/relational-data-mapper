import { create } from 'zustand';
import type { CanvasNode, CanvasEdge, CanvasState, MappingProject } from '@/types/mapping';

interface MappingState {
  currentProject: MappingProject | null;
  nodes: CanvasNode[];
  edges: CanvasEdge[];
  viewport: { x: number; y: number; zoom: number };
  selectedNodeId: string | null;
  selectedEdgeId: string | null;
  isDirty: boolean;

  setProject: (project: MappingProject) => void;
  setNodes: (nodes: CanvasNode[]) => void;
  setEdges: (edges: CanvasEdge[]) => void;
  addNode: (node: CanvasNode) => void;
  updateNode: (id: string, data: Partial<CanvasNode>) => void;
  removeNode: (id: string) => void;
  addEdge: (edge: CanvasEdge) => void;
  removeEdge: (id: string) => void;
  setSelectedNode: (id: string | null) => void;
  setSelectedEdge: (id: string | null) => void;
  setViewport: (viewport: { x: number; y: number; zoom: number }) => void;
  getCanvasState: () => CanvasState;
  markClean: () => void;
  reset: () => void;
}

const INITIAL_VIEWPORT = { x: 0, y: 0, zoom: 1 };

export const useMappingStore = create<MappingState>()((set, get) => ({
  currentProject: null,
  nodes: [],
  edges: [],
  viewport: INITIAL_VIEWPORT,
  selectedNodeId: null,
  selectedEdgeId: null,
  isDirty: false,

  setProject: (project: MappingProject) => {
    set({
      currentProject: project,
      nodes: project.canvas_state?.nodes ?? [],
      edges: project.canvas_state?.edges ?? [],
      viewport: project.canvas_state?.viewport ?? INITIAL_VIEWPORT,
      isDirty: false,
    });
  },

  setNodes: (nodes: CanvasNode[]) => set({ nodes, isDirty: true }),

  setEdges: (edges: CanvasEdge[]) => set({ edges, isDirty: true }),

  addNode: (node: CanvasNode) =>
    set((state) => ({ nodes: [...state.nodes, node], isDirty: true })),

  updateNode: (id: string, data: Partial<CanvasNode>) =>
    set((state) => ({
      nodes: state.nodes.map((n) => (n.id === id ? { ...n, ...data } : n)),
      isDirty: true,
    })),

  removeNode: (id: string) =>
    set((state) => ({
      nodes: state.nodes.filter((n) => n.id !== id),
      edges: state.edges.filter((e) => e.source !== id && e.target !== id),
      selectedNodeId: state.selectedNodeId === id ? null : state.selectedNodeId,
      isDirty: true,
    })),

  addEdge: (edge: CanvasEdge) =>
    set((state) => ({ edges: [...state.edges, edge], isDirty: true })),

  removeEdge: (id: string) =>
    set((state) => ({
      edges: state.edges.filter((e) => e.id !== id),
      selectedEdgeId: state.selectedEdgeId === id ? null : state.selectedEdgeId,
      isDirty: true,
    })),

  setSelectedNode: (id: string | null) =>
    set({ selectedNodeId: id, selectedEdgeId: null }),

  setSelectedEdge: (id: string | null) =>
    set({ selectedEdgeId: id, selectedNodeId: null }),

  setViewport: (viewport) => set({ viewport }),

  getCanvasState: (): CanvasState => {
    const state = get();
    return {
      nodes: state.nodes,
      edges: state.edges,
      viewport: state.viewport,
    };
  },

  markClean: () => set({ isDirty: false }),

  reset: () =>
    set({
      currentProject: null,
      nodes: [],
      edges: [],
      viewport: INITIAL_VIEWPORT,
      selectedNodeId: null,
      selectedEdgeId: null,
      isDirty: false,
    }),
}));
