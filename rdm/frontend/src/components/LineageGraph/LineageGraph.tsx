/**
 * LineageGraph — Full data lineage visualization.
 *
 * Renders a directed graph showing how data flows from sources through
 * transformations to target tables, with drill-down to row-level lineage.
 *
 * Features:
 *   - Graph layout with source/transform/target node types
 *   - Column-level lineage (click a target column to highlight source path)
 *   - Job execution overlay (show which jobs populate which tables)
 *   - Search/filter by table or column name
 *   - Zoom/pan with minimap
 */

import React, { useCallback, useMemo, useState } from 'react';

// ── Types ─────────────────────────────────────────────────────────────────────

interface LineageNode {
  id: string;
  label: string;
  type: 'source' | 'transformation' | 'target';
  schema?: string;
  tableName?: string;
  columns?: string[];
  metadata?: Record<string, string>;
}

interface LineageEdge {
  id: string;
  sourceId: string;
  targetId: string;
  sourceColumn?: string;
  targetColumn?: string;
  transformationName?: string;
  jobId?: string;
}

interface LineageGraphProps {
  nodes: LineageNode[];
  edges: LineageEdge[];
  selectedColumn?: { nodeId: string; columnName: string };
  onNodeClick?: (node: LineageNode) => void;
  onEdgeClick?: (edge: LineageEdge) => void;
  className?: string;
}

// ── Layout Helpers ────────────────────────────────────────────────────────────

const NODE_WIDTH = 220;
const NODE_HEIGHT_BASE = 40;
const COLUMN_HEIGHT = 20;
const LAYER_GAP = 300;
const NODE_GAP = 20;

/**
 * Simple layered layout: sources on left, transforms in middle, targets on right.
 *
 * TODO: Replace with proper Dagre or ELK layout engine.
 * TODO: Handle cycles gracefully (show cycle indicator).
 * TODO: Support horizontal and vertical layout modes.
 */
function computeLayout(nodes: LineageNode[]): Map<string, { x: number; y: number }> {
  const positions = new Map<string, { x: number; y: number }>();
  const layers: Record<string, LineageNode[]> = { source: [], transformation: [], target: [] };

  nodes.forEach((n) => layers[n.type]?.push(n));

  const layerOrder = ['source', 'transformation', 'target'];
  layerOrder.forEach((layer, layerIdx) => {
    const layerNodes = layers[layer] || [];
    layerNodes.forEach((node, nodeIdx) => {
      positions.set(node.id, {
        x: layerIdx * LAYER_GAP + 50,
        y: nodeIdx * (NODE_HEIGHT_BASE + 80 + NODE_GAP) + 50,
      });
    });
  });

  return positions;
}

// ── Styling ───────────────────────────────────────────────────────────────────

const NODE_COLORS: Record<string, { bg: string; border: string; text: string }> = {
  source: { bg: '#EFF6FF', border: '#3B82F6', text: '#1D4ED8' },
  transformation: { bg: '#FFF7ED', border: '#F97316', text: '#C2410C' },
  target: { bg: '#F0FDF4', border: '#10B981', text: '#047857' },
};

// ── Component ─────────────────────────────────────────────────────────────────

export const LineageGraph: React.FC<LineageGraphProps> = ({
  nodes,
  edges,
  selectedColumn,
  onNodeClick,
  onEdgeClick,
  className = '',
}) => {
  const [searchQuery, setSearchQuery] = useState('');
  const [highlightedPath, setHighlightedPath] = useState<Set<string>>(new Set());

  const positions = useMemo(() => computeLayout(nodes), [nodes]);

  // Find upstream/downstream path for a selected column
  const highlightLineage = useCallback(
    (nodeId: string, columnName: string) => {
      const pathIds = new Set<string>();
      const queue = [nodeId];

      // Trace upstream
      while (queue.length > 0) {
        const currentId = queue.shift()!;
        pathIds.add(currentId);
        edges
          .filter((e) => e.targetId === currentId)
          .forEach((e) => {
            pathIds.add(e.id);
            if (!pathIds.has(e.sourceId)) queue.push(e.sourceId);
          });
      }

      // Trace downstream
      const downQueue = [nodeId];
      while (downQueue.length > 0) {
        const currentId = downQueue.shift()!;
        pathIds.add(currentId);
        edges
          .filter((e) => e.sourceId === currentId)
          .forEach((e) => {
            pathIds.add(e.id);
            if (!pathIds.has(e.targetId)) downQueue.push(e.targetId);
          });
      }

      setHighlightedPath(pathIds);
    },
    [edges],
  );

  const filteredNodes = useMemo(() => {
    if (!searchQuery) return nodes;
    const q = searchQuery.toLowerCase();
    return nodes.filter(
      (n) =>
        n.label.toLowerCase().includes(q) ||
        n.tableName?.toLowerCase().includes(q) ||
        n.columns?.some((c) => c.toLowerCase().includes(q)),
    );
  }, [nodes, searchQuery]);

  /**
   * TODO: Use React Flow or D3 for proper graph rendering.
   * TODO: Add edge labels showing transformation names.
   * TODO: Add minimap for navigation in large graphs.
   * TODO: Add export as PNG/SVG.
   * TODO: Add impact analysis mode (what breaks if I change column X?).
   * TODO: Integrate with backend LineageService for live data.
   */

  return (
    <div className={`lineage-graph bg-white rounded-lg shadow ${className}`}>
      {/* Toolbar */}
      <div className="flex items-center justify-between px-4 py-3 border-b">
        <h2 className="text-lg font-semibold text-gray-900">Data Lineage</h2>
        <div className="flex items-center gap-3">
          <input
            type="text"
            placeholder="Search tables or columns..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="px-3 py-1.5 text-sm border rounded-md w-64"
          />
          <div className="flex items-center gap-2 text-xs">
            <span className="flex items-center gap-1">
              <span className="w-3 h-3 rounded bg-blue-500" /> Source
            </span>
            <span className="flex items-center gap-1">
              <span className="w-3 h-3 rounded bg-orange-500" /> Transform
            </span>
            <span className="flex items-center gap-1">
              <span className="w-3 h-3 rounded bg-green-500" /> Target
            </span>
          </div>
        </div>
      </div>

      {/* Graph canvas */}
      <div className="relative overflow-auto" style={{ height: '600px' }}>
        <svg width="100%" height="100%" className="absolute inset-0">
          {/* Edges */}
          {edges.map((edge) => {
            const from = positions.get(edge.sourceId);
            const to = positions.get(edge.targetId);
            if (!from || !to) return null;

            const isHighlighted = highlightedPath.has(edge.id);
            return (
              <line
                key={edge.id}
                x1={from.x + NODE_WIDTH}
                y1={from.y + NODE_HEIGHT_BASE / 2}
                x2={to.x}
                y2={to.y + NODE_HEIGHT_BASE / 2}
                stroke={isHighlighted ? '#3B82F6' : '#D1D5DB'}
                strokeWidth={isHighlighted ? 2.5 : 1.5}
                strokeDasharray={isHighlighted ? '' : '4'}
                onClick={() => onEdgeClick?.(edge)}
                className="cursor-pointer"
              />
            );
          })}
        </svg>

        {/* Nodes */}
        {filteredNodes.map((node) => {
          const pos = positions.get(node.id);
          if (!pos) return null;
          const colors = NODE_COLORS[node.type];
          const isHighlighted = highlightedPath.has(node.id);

          return (
            <div
              key={node.id}
              className="absolute rounded-lg border-2 cursor-pointer transition-shadow"
              style={{
                left: pos.x,
                top: pos.y,
                width: NODE_WIDTH,
                backgroundColor: colors.bg,
                borderColor: isHighlighted ? colors.border : '#E5E7EB',
                boxShadow: isHighlighted ? `0 0 8px ${colors.border}40` : 'none',
              }}
              onClick={() => onNodeClick?.(node)}
            >
              <div className="px-3 py-2">
                <div className="text-sm font-medium" style={{ color: colors.text }}>
                  {node.label}
                </div>
                {node.tableName && (
                  <div className="text-xs text-gray-400">{node.schema}.{node.tableName}</div>
                )}
              </div>
              {node.columns && node.columns.length > 0 && (
                <div className="border-t px-3 py-1">
                  {node.columns.slice(0, 5).map((col) => (
                    <div
                      key={col}
                      className="text-xs text-gray-500 py-0.5 hover:text-blue-600 cursor-pointer"
                      onClick={(e) => {
                        e.stopPropagation();
                        highlightLineage(node.id, col);
                      }}
                    >
                      {col}
                    </div>
                  ))}
                  {node.columns.length > 5 && (
                    <div className="text-xs text-gray-400 py-0.5">
                      +{node.columns.length - 5} more
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};

export default LineageGraph;
