'use client';

import { memo } from 'react';
import { Handle, Position, type NodeProps } from 'reactflow';
import { cn } from '@/utils/cn';
import { Badge } from '@/components/ui/Badge';
import { Database, Key, Link2 } from 'lucide-react';
import type { SchemaColumn } from '@/types/mapping';

interface TargetNodeData {
  label: string;
  schema: string;
  columns: SchemaColumn[];
  database?: string;
}

function TargetNodeComponent({ data, selected }: NodeProps<TargetNodeData>) {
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
        'min-w-[260px] rounded-xl border bg-rdm-bg-surface shadow-lg transition-all',
        selected
          ? 'border-rdm-secondary ring-2 ring-rdm-secondary/30'
          : 'border-rdm-bg-light hover:border-rdm-secondary/50',
      )}
    >
      {/* Header */}
      <div className="flex items-center gap-2 border-b border-rdm-bg-light px-4 py-3">
        <div className="rounded-lg bg-rdm-secondary/10 p-1.5">
          <Database className="h-4 w-4 text-rdm-secondary" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-rdm-text-primary">
            {data.label}
          </p>
          <p className="truncate text-xs text-rdm-text-muted">
            {data.schema}
            {data.database ? ` @ ${data.database}` : ''}
          </p>
        </div>
        <Badge variant="neutral" size="sm">
          Target
        </Badge>
      </div>

      {/* Column list */}
      <div className="max-h-[300px] overflow-y-auto py-1">
        {data.columns.map((col) => (
          <div
            key={col.name}
            className="group relative flex items-center gap-2 px-4 py-1.5 hover:bg-rdm-bg-light/50"
          >
            <Handle
              type="target"
              position={Position.Left}
              id={`target-${data.label}-${col.name}`}
              className="!absolute !left-0 !h-3 !w-3 !rounded-full !border-2 !border-rdm-bg-surface !bg-rdm-secondary opacity-0 transition-opacity group-hover:opacity-100"
              style={{ top: '50%', transform: 'translate(-50%, -50%)' }}
            />
            <div className="flex items-center gap-1">
              {col.primary_key && (
                <Key className="h-3 w-3 shrink-0 text-rdm-warning" />
              )}
              {col.foreign_key && (
                <Link2 className="h-3 w-3 shrink-0 text-rdm-accent" />
              )}
            </div>
            <span
              className={cn(
                'flex-1 truncate text-xs',
                col.nullable
                  ? 'text-rdm-text-muted'
                  : 'font-medium text-rdm-text-primary',
              )}
            >
              {col.name}
              {!col.nullable && (
                <span className="ml-1 text-rdm-error">*</span>
              )}
            </span>
            <Badge variant={typeVariant(col.type)} size="sm">
              {col.type}
            </Badge>
          </div>
        ))}
        {data.columns.length === 0 && (
          <p className="px-4 py-3 text-xs text-rdm-text-muted italic">
            No columns in table
          </p>
        )}
      </div>

      {/* Footer */}
      <div className="border-t border-rdm-bg-light px-4 py-2 flex items-center justify-between">
        <p className="text-xs text-rdm-text-muted">
          {data.columns.length} column{data.columns.length !== 1 ? 's' : ''}
        </p>
        <p className="text-xs text-rdm-text-muted">
          {data.columns.filter((c) => !c.nullable).length} required
        </p>
      </div>
    </div>
  );
}

export const TargetNode = memo(TargetNodeComponent);
