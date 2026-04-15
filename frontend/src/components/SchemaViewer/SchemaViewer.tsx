'use client';

import { useMemo, useCallback } from 'react';
import ReactFlow, {
  Background,
  Controls,
  MiniMap,
  type Node,
  type Edge,
  BackgroundVariant,
  MarkerType,
} from 'reactflow';
import 'reactflow/dist/style.css';

import { cn } from '@/utils/cn';
import { TableNode } from './TableNode';
import type { SchemaTable } from '@/types/mapping';

interface SchemaViewerProps {
  tables: SchemaTable[];
  className?: string;
  onTableSelect?: (tableName: string) => void;
}

const nodeTypes = { table: TableNode };

const NODE_WIDTH = 240;
const NODE_GAP_X = 320;
const NODE_GAP_Y = 40;

export function SchemaViewer({
  tables,
  className,
  onTableSelect,
}: SchemaViewerProps) {
  const { nodes, edges } = useMemo(() => {
    const flowNodes: Node[] = [];
    const flowEdges: Edge[] = [];
    const tablePositions = new Map<string, { x: number; y: number }>();

    // Topological-ish layout: tables with no FK deps first (leftmost column)
    const deps = new Map<string, Set<string>>();
    const allTableNames = new Set(tables.map((t) => t.name));

    for (const table of tables) {
      const tableDeps = new Set<string>();
      for (const col of table.columns) {
        if (col.foreign_key && allTableNames.has(col.foreign_key.table)) {
          tableDeps.add(col.foreign_key.table);
        }
      }
      deps.set(table.name, tableDeps);
    }

    // Assign layers
    const layers: string[][] = [];
    const placed = new Set<string>();

    while (placed.size < tables.length) {
      const layer: string[] = [];
      for (const table of tables) {
        if (placed.has(table.name)) continue;
        const tableDeps = deps.get(table.name) || new Set();
        const unresolved = [...tableDeps].filter((d) => !placed.has(d));
        if (unresolved.length === 0) {
          layer.push(table.name);
        }
      }
      if (layer.length === 0) {
        // Circular deps — place remaining
        for (const table of tables) {
          if (!placed.has(table.name)) layer.push(table.name);
        }
      }
      layer.forEach((n) => placed.add(n));
      layers.push(layer);
    }

    // Position nodes
    layers.forEach((layer, colIdx) => {
      layer.forEach((tableName, rowIdx) => {
        const x = colIdx * NODE_GAP_X;
        const y = rowIdx * (200 + NODE_GAP_Y);
        tablePositions.set(tableName, { x, y });
      });
    });

    // Create nodes
    for (const table of tables) {
      const pos = tablePositions.get(table.name) || { x: 0, y: 0 };
      flowNodes.push({
        id: `table-${table.name}`,
        type: 'table',
        position: pos,
        data: {
          label: table.name,
          schema: table.schema,
          columns: table.columns,
        },
      });
    }

    // Create FK edges
    for (const table of tables) {
      for (const col of table.columns) {
        if (col.foreign_key && allTableNames.has(col.foreign_key.table)) {
          flowEdges.push({
            id: `fk-${table.name}-${col.name}-${col.foreign_key.table}-${col.foreign_key.column}`,
            source: `table-${col.foreign_key.table}`,
            target: `table-${table.name}`,
            sourceHandle: `fk-source-${col.foreign_key.table}-${col.foreign_key.column}`,
            targetHandle: `fk-target-${table.name}-${col.name}`,
            type: 'smoothstep',
            animated: true,
            style: { stroke: '#06B6D4', strokeWidth: 1.5 },
            markerEnd: {
              type: MarkerType.ArrowClosed,
              color: '#06B6D4',
              width: 16,
              height: 16,
            },
            label: `${col.name}`,
            labelStyle: {
              fontSize: 10,
              fill: '#94A3B8',
            },
            labelBgStyle: {
              fill: '#1E293B',
              fillOpacity: 0.9,
            },
          });
        }
      }
    }

    return { nodes: flowNodes, edges: flowEdges };
  }, [tables]);

  const handleNodeClick = useCallback(
    (_: React.MouseEvent, node: Node) => {
      const tableName = node.id.replace('table-', '');
      onTableSelect?.(tableName);
    },
    [onTableSelect],
  );

  return (
    <div className={cn('h-full w-full', className)}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodeClick={handleNodeClick}
        fitView
        fitViewOptions={{ padding: 0.3 }}
        proOptions={{ hideAttribution: true }}
        className="bg-rdm-bg-dark"
        nodesDraggable
        nodesConnectable={false}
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
          nodeColor="#06B6D4"
          maskColor="rgba(15, 23, 42, 0.8)"
          className="!border-rdm-bg-light !bg-rdm-bg-surface !shadow-lg"
        />
      </ReactFlow>
    </div>
  );
}
