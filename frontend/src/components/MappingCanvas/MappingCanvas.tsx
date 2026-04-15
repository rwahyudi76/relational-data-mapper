'use client';

import { useCallback, useRef, useMemo } from 'react';
import ReactFlow, {
  Background,
  Controls,
  MiniMap,
  Panel,
  addEdge,
  useNodesState,
  useEdgesState,
  type Connection,
  type Edge,
  type Node,
  type OnConnect,
  type OnEdgesChange,
  type OnNodesChange,
  type ReactFlowInstance,
  BackgroundVariant,
} from 'reactflow';
import 'reactflow/dist/style.css';

import { cn } from '@/utils/cn';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { SourceNode } from './SourceNode';
import { TargetNode } from './TargetNode';
import { MappingEdge } from './MappingEdge';
import { BulkActions } from './BulkActions';
import { useMappingStore } from '@/stores/mappingStore';
import type { SchemaColumn, TransformType } from '@/types/mapping';
import {
  Save,
  Undo2,
  Redo2,
  ZoomIn,
  ZoomOut,
  Maximize,
  Play,
  Download,
} from 'lucide-react';

interface MappingCanvasProps {
  projectId: string;
  sourceColumns: SchemaColumn[];
  targetColumns: SchemaColumn[];
  onSave?: () => void;
  onRunJob?: () => void;
  onExportSQL?: () => void;
  className?: string;
}

const nodeTypes = {
  source_table: SourceNode,
  target_table: TargetNode,
};

const edgeTypes = {
  mapping: MappingEdge,
};

export function MappingCanvas({
  projectId,
  sourceColumns,
  targetColumns,
  onSave,
  onRunJob,
  onExportSQL,
  className,
}: MappingCanvasProps) {
  const reactFlowRef = useRef<ReactFlowInstance | null>(null);
  const {
    nodes: storeNodes,
    edges: storeEdges,
    isDirty,
    setNodes: setStoreNodes,
    setEdges: setStoreEdges,
    addEdge: addStoreEdge,
    removeEdge,
    setSelectedEdge,
    setSelectedNode,
    selectedEdgeId,
  } = useMappingStore();

  const [nodes, setNodes, onNodesChange] = useNodesState(
    storeNodes.map((n) => ({
      id: n.id,
      type: n.type,
      position: n.position,
      data: n.data,
      selected: false,
    })),
  );

  const [edges, setEdges, onEdgesChange] = useEdgesState(
    storeEdges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      sourceHandle: e.source_handle,
      targetHandle: e.target_handle,
      type: 'mapping',
      data: {
        transform: e.data?.transform || 'direct',
        expression: e.data?.expression,
        isSelected: e.id === selectedEdgeId,
        onDelete: (edgeId: string) => {
          removeEdge(edgeId);
          setEdges((eds) => eds.filter((ed) => ed.id !== edgeId));
        },
        onSelect: (edgeId: string) => setSelectedEdge(edgeId),
      },
    })),
  );

  const handleNodesChange: OnNodesChange = useCallback(
    (changes) => {
      onNodesChange(changes);
    },
    [onNodesChange],
  );

  const handleEdgesChange: OnEdgesChange = useCallback(
    (changes) => {
      onEdgesChange(changes);
    },
    [onEdgesChange],
  );

  const handleConnect: OnConnect = useCallback(
    (connection: Connection) => {
      if (!connection.source || !connection.target) return;

      const newEdge: Edge = {
        id: `edge-${connection.sourceHandle}-${connection.targetHandle}-${Date.now()}`,
        source: connection.source,
        target: connection.target,
        sourceHandle: connection.sourceHandle,
        targetHandle: connection.targetHandle,
        type: 'mapping',
        data: {
          transform: 'direct' as TransformType,
          onDelete: (edgeId: string) => {
            removeEdge(edgeId);
            setEdges((eds) => eds.filter((ed) => ed.id !== edgeId));
          },
          onSelect: (edgeId: string) => setSelectedEdge(edgeId),
        },
      };

      setEdges((eds) => addEdge(newEdge, eds));
      addStoreEdge({
        id: newEdge.id,
        source: connection.source,
        target: connection.target,
        source_handle: connection.sourceHandle || '',
        target_handle: connection.targetHandle || '',
        data: { transform: 'direct' },
      });
    },
    [addStoreEdge, removeEdge, setEdges, setSelectedEdge],
  );

  const handleNodeClick = useCallback(
    (_: React.MouseEvent, node: Node) => {
      setSelectedNode(node.id);
      setSelectedEdge(null);
    },
    [setSelectedNode, setSelectedEdge],
  );

  const handleEdgeClick = useCallback(
    (_: React.MouseEvent, edge: Edge) => {
      setSelectedEdge(edge.id);
      setSelectedNode(null);
    },
    [setSelectedEdge, setSelectedNode],
  );

  const handlePaneClick = useCallback(() => {
    setSelectedNode(null);
    setSelectedEdge(null);
  }, [setSelectedNode, setSelectedEdge]);

  const handleFitView = useCallback(() => {
    reactFlowRef.current?.fitView({ padding: 0.2, duration: 300 });
  }, []);

  const selectedEdges = useMemo(
    () => edges.filter((e) => e.selected),
    [edges],
  );

  return (
    <div className={cn('relative flex h-full w-full flex-col', className)}>
      {/* Toolbar */}
      <div className="flex items-center justify-between border-b border-rdm-bg-light bg-rdm-bg-surface px-4 py-2">
        <div className="flex items-center gap-2">
          <Button variant="ghost" size="sm" onClick={onSave} disabled={!isDirty}>
            <Save className="h-4 w-4" />
          </Button>
          <Button variant="ghost" size="sm" disabled>
            <Undo2 className="h-4 w-4" />
          </Button>
          <Button variant="ghost" size="sm" disabled>
            <Redo2 className="h-4 w-4" />
          </Button>
          <div className="h-5 w-px bg-rdm-bg-light" />
          <Button variant="ghost" size="sm" onClick={handleFitView}>
            <Maximize className="h-4 w-4" />
          </Button>
          {isDirty && (
            <Badge variant="warning" size="sm" dot>
              Unsaved
            </Badge>
          )}
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={onExportSQL}>
            <Download className="h-4 w-4 mr-1" />
            SQL
          </Button>
          <Button variant="primary" size="sm" onClick={onRunJob}>
            <Play className="h-4 w-4 mr-1" />
            Run Job
          </Button>
        </div>
      </div>

      {/* Canvas */}
      <div className="flex-1">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          onNodesChange={handleNodesChange}
          onEdgesChange={handleEdgesChange}
          onConnect={handleConnect}
          onNodeClick={handleNodeClick}
          onEdgeClick={handleEdgeClick}
          onPaneClick={handlePaneClick}
          onInit={(instance) => {
            reactFlowRef.current = instance;
          }}
          fitView
          fitViewOptions={{ padding: 0.2 }}
          defaultEdgeOptions={{ type: 'mapping' }}
          connectionLineStyle={{ stroke: '#3B82F6', strokeWidth: 2 }}
          connectionLineType="bezier"
          proOptions={{ hideAttribution: true }}
          className="bg-rdm-bg-dark"
        >
          <Background
            variant={BackgroundVariant.Dots}
            gap={20}
            size={1}
            color="#334155"
          />
          <Controls
            className="!border-rdm-bg-light !bg-rdm-bg-surface !shadow-lg [&>button]:!border-rdm-bg-light [&>button]:!bg-rdm-bg-surface [&>button]:!text-rdm-text-muted [&>button:hover]:!bg-rdm-bg-light"
            showInteractive={false}
          />
          <MiniMap
            nodeColor={(node) => {
              if (node.type === 'source_table') return '#3B82F6';
              if (node.type === 'target_table') return '#8B5CF6';
              return '#334155';
            }}
            maskColor="rgba(15, 23, 42, 0.8)"
            className="!border-rdm-bg-light !bg-rdm-bg-surface !shadow-lg"
          />
          <Panel position="bottom-center">
            <BulkActions
              selectedEdges={selectedEdges}
              onBulkTransform={(transform) => {
                setEdges((eds) =>
                  eds.map((e) =>
                    e.selected ? { ...e, data: { ...e.data, transform } } : e,
                  ),
                );
              }}
              onBulkDelete={() => {
                const selectedIds = selectedEdges.map((e) => e.id);
                setEdges((eds) => eds.filter((e) => !selectedIds.includes(e.id)));
                selectedIds.forEach((id) => removeEdge(id));
              }}
            />
          </Panel>
        </ReactFlow>
      </div>
    </div>
  );
}
