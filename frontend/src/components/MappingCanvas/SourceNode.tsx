'use client';

import { memo } from 'react';
import { Handle, Position, type NodeProps } from 'reactflow';
import { cn } from '@/utils/cn';
import { Badge } from '@/components/ui/Badge';
import { FileSpreadsheet } from 'lucide-react';
import type { SchemaColumn } from '@/types/mapping';

interface SourceNodeData {
  label: string;
  columns: SchemaColumn[];
  fileName?: string;
  sheetName?: string;
}

function SourceNodeComponent({ data, selected }: NodeProps<SourceNodeData>) {
  const typeVariant = (type: string): 'info' | 'success' | 'warning' | 'neutral' => {
    const lower = type.toLowerCase();
    if (['int', 'integer', 'bigint', 'smallint', 'float', 'double', 'decimal', 'numeric'].some((t) => lower.includes(t))) return 'info';
    if (['varchar', 'text', 'char', 'string'].some((t) => lower.includes(t))) return 'success';
    if (['date', 'time', 'timestamp', 'datetime'].some((t) => lower.includes(t))) return 'warning';
    return 'neutral';
  };

  return (
    <div
      className={cn(
        'min-w-[240px] rounded-xl border bg-rdm-bg-surface shadow-lg transition-all',
        selected
          ? 'border-rdm-primary ring-2 ring-rdm-primary/30'
          : 'border-rdm-bg-light hover:border-rdm-primary/50',
      )}
    >
      {/* Header */}
      <div className="flex items-center gap-2 border-b border-rdm-bg-light px-4 py-3">
        <div className="rounded-lg bg-rdm-primary/10 p-1.5">
          <FileSpreadsheet className="h-4 w-4 text-rdm-primary" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-rdm-text-primary">
            {data.label}
          </p>
          {data.fileName && (
            <p className="truncate text-xs text-rdm-text-muted">
              {data.fileName}
              {data.sheetName ? ` / ${data.sheetName}` : ''}
            </p>
          )}
        </div>
        <Badge variant="info" size="sm">
          Source
        </Badge>
      </div>

      {/* Column list */}
      <div className="max-h-[300px] overflow-y-auto py-1">
        {data.columns.map((col, idx) => (
          <div
            key={col.name}
            className="group relative flex items-center gap-2 px-4 py-1.5 hover:bg-rdm-bg-light/50"
          >
            <span className="flex-1 truncate text-xs text-rdm-text-primary">
              {col.name}
            </span>
            <Badge variant={typeVariant(col.type)} size="sm">
              {col.type}
            </Badge>
            <Handle
              type="source"
              position={Position.Right}
              id={`source-${data.label}-${col.name}`}
              className="!absolute !right-0 !h-3 !w-3 !rounded-full !border-2 !border-rdm-bg-surface !bg-rdm-primary opacity-0 transition-opacity group-hover:opacity-100"
              style={{ top: '50%', transform: 'translate(50%, -50%)' }}
            />
          </div>
        ))}
        {data.columns.length === 0 && (
          <p className="px-4 py-3 text-xs text-rdm-text-muted italic">
            No columns detected
          </p>
        )}
      </div>

      {/* Footer */}
      <div className="border-t border-rdm-bg-light px-4 py-2">
        <p className="text-xs text-rdm-text-muted">
          {data.columns.length} column{data.columns.length !== 1 ? 's' : ''}
        </p>
      </div>
    </div>
  );
}

export const SourceNode = memo(SourceNodeComponent);
