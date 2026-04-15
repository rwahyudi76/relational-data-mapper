'use client';

import { memo } from 'react';
import { Handle, Position, type NodeProps } from 'reactflow';
import { cn } from '@/utils/cn';
import { Badge } from '@/components/ui/Badge';
import { Table2, Key, Link2 } from 'lucide-react';
import type { SchemaColumn } from '@/types/mapping';

interface TableNodeData {
  label: string;
  schema: string;
  columns: SchemaColumn[];
}

function TableNodeComponent({ data, selected }: NodeProps<TableNodeData>) {
  return (
    <div
      className={cn(
        'min-w-[220px] rounded-xl border bg-rdm-bg-surface shadow-lg transition-all',
        selected
          ? 'border-rdm-accent ring-2 ring-rdm-accent/30'
          : 'border-rdm-bg-light hover:border-rdm-accent/50',
      )}
    >
      {/* Header */}
      <div className="flex items-center gap-2 rounded-t-xl bg-rdm-accent/10 border-b border-rdm-bg-light px-4 py-2.5">
        <Table2 className="h-4 w-4 text-rdm-accent" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-rdm-text-primary">
            {data.label}
          </p>
          <p className="text-[10px] text-rdm-text-muted">{data.schema}</p>
        </div>
      </div>

      {/* Columns */}
      <div className="max-h-[250px] overflow-y-auto py-1">
        {data.columns.map((col) => {
          const hasFk = !!col.foreign_key;
          return (
            <div
              key={col.name}
              className="group relative flex items-center gap-2 px-4 py-1 hover:bg-rdm-bg-light/50"
            >
              {/* FK target handle */}
              {hasFk && (
                <Handle
                  type="target"
                  position={Position.Left}
                  id={`fk-target-${data.label}-${col.name}`}
                  className="!absolute !left-0 !h-2.5 !w-2.5 !rounded-full !border-2 !border-rdm-bg-surface !bg-rdm-accent"
                  style={{ top: '50%', transform: 'translate(-50%, -50%)' }}
                />
              )}

              <div className="flex items-center gap-1 shrink-0">
                {col.primary_key && (
                  <Key className="h-3 w-3 text-rdm-warning" />
                )}
                {hasFk && (
                  <Link2 className="h-3 w-3 text-rdm-accent" />
                )}
              </div>

              <span
                className={cn(
                  'flex-1 truncate text-xs',
                  col.primary_key
                    ? 'font-semibold text-rdm-text-primary'
                    : 'text-rdm-text-primary',
                )}
              >
                {col.name}
              </span>

              <span className="text-[10px] text-rdm-text-muted">
                {col.type}
              </span>

              {/* FK source handle for outgoing relations */}
              {col.primary_key && (
                <Handle
                  type="source"
                  position={Position.Right}
                  id={`fk-source-${data.label}-${col.name}`}
                  className="!absolute !right-0 !h-2.5 !w-2.5 !rounded-full !border-2 !border-rdm-bg-surface !bg-rdm-warning"
                  style={{ top: '50%', transform: 'translate(50%, -50%)' }}
                />
              )}
            </div>
          );
        })}
      </div>

      {/* Footer */}
      <div className="border-t border-rdm-bg-light px-4 py-1.5 flex items-center gap-2">
        <Badge variant="neutral" size="sm">
          {data.columns.length} cols
        </Badge>
        {data.columns.some((c) => c.foreign_key) && (
          <Badge variant="info" size="sm">
            FK
          </Badge>
        )}
      </div>
    </div>
  );
}

export const TableNode = memo(TableNodeComponent);
