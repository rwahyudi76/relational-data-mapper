'use client';

import { memo, type MouseEvent } from 'react';
import {
  getBezierPath,
  EdgeLabelRenderer,
  BaseEdge,
  type EdgeProps,
} from 'reactflow';
import { X } from 'lucide-react';
import { cn } from '@/utils/cn';
import type { TransformType } from '@/types/mapping';

interface MappingEdgeData {
  transform?: TransformType;
  expression?: string;
  isSelected?: boolean;
  onDelete?: (edgeId: string) => void;
  onSelect?: (edgeId: string) => void;
}

const transformLabels: Partial<Record<TransformType, string>> = {
  direct: 'Direct',
  concatenate: 'Concat',
  split: 'Split',
  lookup: 'Lookup',
  calculate: 'Calc',
  format: 'Format',
  conditional: 'If/Else',
  aggregate: 'Agg',
  custom_sql: 'SQL',
};

const transformColors: Partial<Record<TransformType, string>> = {
  direct: '#3B82F6',
  concatenate: '#8B5CF6',
  split: '#06B6D4',
  lookup: '#F59E0B',
  calculate: '#22C55E',
  format: '#EC4899',
  conditional: '#F97316',
  aggregate: '#14B8A6',
  custom_sql: '#6366F1',
};

function MappingEdgeComponent({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  data,
  selected,
}: EdgeProps<MappingEdgeData>) {
  const [edgePath, labelX, labelY] = getBezierPath({
    sourceX,
    sourceY,
    sourcePosition,
    targetX,
    targetY,
    targetPosition,
  });

  const transform = data?.transform || 'direct';
  const color = transformColors[transform] || '#3B82F6';

  const handleDelete = (e: MouseEvent) => {
    e.stopPropagation();
    data?.onDelete?.(id);
  };

  const handleSelect = (e: MouseEvent) => {
    e.stopPropagation();
    data?.onSelect?.(id);
  };

  return (
    <>
      <BaseEdge
        id={id}
        path={edgePath}
        style={{
          stroke: color,
          strokeWidth: selected ? 3 : 2,
          strokeDasharray: transform === 'direct' ? undefined : '6 3',
          filter: selected ? `drop-shadow(0 0 4px ${color}80)` : undefined,
          transition: 'stroke-width 0.2s, filter 0.2s',
        }}
      />
      {/* Animated dot along the edge */}
      <circle r="3" fill={color}>
        <animateMotion dur="3s" repeatCount="indefinite" path={edgePath} />
      </circle>

      <EdgeLabelRenderer>
        <div
          className={cn(
            'nodrag nopan absolute flex items-center gap-1 rounded-full border px-2 py-0.5',
            'cursor-pointer transition-all hover:scale-105',
            selected
              ? 'border-rdm-primary bg-rdm-bg-surface shadow-lg'
              : 'border-rdm-bg-light bg-rdm-bg-surface/90 shadow',
          )}
          style={{
            transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
            pointerEvents: 'all',
          }}
          onClick={handleSelect}
        >
          <span
            className="h-2 w-2 rounded-full"
            style={{ backgroundColor: color }}
          />
          <span className="text-[10px] font-medium text-rdm-text-primary">
            {transformLabels[transform] || transform}
          </span>
          {selected && (
            <button
              onClick={handleDelete}
              className="ml-1 rounded-full p-0.5 text-rdm-text-muted hover:bg-rdm-error/20 hover:text-rdm-error transition-colors"
            >
              <X className="h-3 w-3" />
            </button>
          )}
        </div>
      </EdgeLabelRenderer>
    </>
  );
}

export const MappingEdge = memo(MappingEdgeComponent);
