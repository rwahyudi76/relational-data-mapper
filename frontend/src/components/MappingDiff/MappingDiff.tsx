'use client';

import { useMemo } from 'react';
import { cn } from '@/utils/cn';
import { Card, CardHeader, CardBody } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import type { CanvasEdge, TransformType } from '@/types/mapping';
import { Plus, Minus, RefreshCw, ArrowRight, GitCompare } from 'lucide-react';

interface MappingVersion {
  id: string;
  label: string;
  edges: CanvasEdge[];
  createdAt: string;
}

interface MappingDiffProps {
  versionA: MappingVersion;
  versionB: MappingVersion;
  className?: string;
}

interface DiffEntry {
  type: 'added' | 'removed' | 'changed';
  sourceColumn: string;
  targetColumn: string;
  oldTransform?: TransformType;
  newTransform?: TransformType;
  edgeA?: CanvasEdge;
  edgeB?: CanvasEdge;
}

function edgeKey(edge: CanvasEdge): string {
  return `${edge.source_handle}::${edge.target_handle}`;
}

export function MappingDiff({
  versionA,
  versionB,
  className,
}: MappingDiffProps) {
  const diff = useMemo(() => {
    const mapA = new Map(versionA.edges.map((e) => [edgeKey(e), e]));
    const mapB = new Map(versionB.edges.map((e) => [edgeKey(e), e]));
    const entries: DiffEntry[] = [];

    // Removed: in A but not B
    for (const [key, edgeA] of mapA) {
      if (!mapB.has(key)) {
        entries.push({
          type: 'removed',
          sourceColumn: edgeA.source_handle,
          targetColumn: edgeA.target_handle,
          oldTransform: edgeA.data?.transform,
          edgeA,
        });
      }
    }

    // Added: in B but not A
    for (const [key, edgeB] of mapB) {
      if (!mapA.has(key)) {
        entries.push({
          type: 'added',
          sourceColumn: edgeB.source_handle,
          targetColumn: edgeB.target_handle,
          newTransform: edgeB.data?.transform,
          edgeB,
        });
      }
    }

    // Changed: in both but different transform
    for (const [key, edgeA] of mapA) {
      const edgeB = mapB.get(key);
      if (edgeB && edgeA.data?.transform !== edgeB.data?.transform) {
        entries.push({
          type: 'changed',
          sourceColumn: edgeA.source_handle,
          targetColumn: edgeA.target_handle,
          oldTransform: edgeA.data?.transform,
          newTransform: edgeB.data?.transform,
          edgeA,
          edgeB,
        });
      }
    }

    return entries;
  }, [versionA, versionB]);

  const added = diff.filter((d) => d.type === 'added');
  const removed = diff.filter((d) => d.type === 'removed');
  const changed = diff.filter((d) => d.type === 'changed');

  return (
    <div className={cn('space-y-4', className)}>
      {/* Header */}
      <Card>
        <CardBody>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <GitCompare className="h-5 w-5 text-rdm-primary" />
              <div>
                <h2 className="text-base font-semibold text-rdm-text-primary">
                  Mapping Diff
                </h2>
                <p className="text-xs text-rdm-text-muted">
                  Comparing two mapping versions
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2 text-sm">
              <Badge variant="info" size="sm">{versionA.label}</Badge>
              <ArrowRight className="h-3.5 w-3.5 text-rdm-text-muted" />
              <Badge variant="success" size="sm">{versionB.label}</Badge>
            </div>
          </div>
        </CardBody>
      </Card>

      {/* Summary */}
      <div className="grid grid-cols-3 gap-3">
        <SummaryBadge
          icon={<Plus className="h-4 w-4" />}
          count={added.length}
          label="Added"
          color="success"
        />
        <SummaryBadge
          icon={<Minus className="h-4 w-4" />}
          count={removed.length}
          label="Removed"
          color="error"
        />
        <SummaryBadge
          icon={<RefreshCw className="h-4 w-4" />}
          count={changed.length}
          label="Changed"
          color="warning"
        />
      </div>

      {/* Diff entries */}
      {diff.length === 0 ? (
        <Card>
          <CardBody>
            <p className="text-center text-sm text-rdm-text-muted py-8">
              No differences found between versions.
            </p>
          </CardBody>
        </Card>
      ) : (
        <Card>
          <CardHeader>
            <h3 className="text-sm font-semibold text-rdm-text-primary">
              Changes ({diff.length})
            </h3>
          </CardHeader>
          <CardBody>
            <div className="space-y-2">
              {diff.map((entry, idx) => (
                <DiffRow key={idx} entry={entry} />
              ))}
            </div>
          </CardBody>
        </Card>
      )}
    </div>
  );
}

function SummaryBadge({
  icon,
  count,
  label,
  color,
}: {
  icon: React.ReactNode;
  count: number;
  label: string;
  color: 'success' | 'error' | 'warning';
}) {
  const bgMap = {
    success: 'bg-rdm-success/10 text-rdm-success',
    error: 'bg-rdm-error/10 text-rdm-error',
    warning: 'bg-rdm-warning/10 text-rdm-warning',
  };

  return (
    <Card>
      <CardBody>
        <div className="flex items-center gap-2">
          <div className={cn('rounded-lg p-1.5', bgMap[color])}>{icon}</div>
          <div>
            <p className="text-lg font-bold text-rdm-text-primary">{count}</p>
            <p className="text-xs text-rdm-text-muted">{label}</p>
          </div>
        </div>
      </CardBody>
    </Card>
  );
}

function DiffRow({ entry }: { entry: DiffEntry }) {
  const bgMap = {
    added: 'border-rdm-success/20 bg-rdm-success/5',
    removed: 'border-rdm-error/20 bg-rdm-error/5',
    changed: 'border-rdm-warning/20 bg-rdm-warning/5',
  };

  const iconMap = {
    added: <Plus className="h-3.5 w-3.5 text-rdm-success" />,
    removed: <Minus className="h-3.5 w-3.5 text-rdm-error" />,
    changed: <RefreshCw className="h-3.5 w-3.5 text-rdm-warning" />,
  };

  return (
    <div
      className={cn(
        'flex items-center gap-3 rounded-lg border px-3 py-2',
        bgMap[entry.type],
      )}
    >
      {iconMap[entry.type]}
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 text-sm">
          <span className="truncate font-medium text-rdm-text-primary">
            {entry.sourceColumn}
          </span>
          <ArrowRight className="h-3 w-3 shrink-0 text-rdm-text-muted" />
          <span className="truncate font-medium text-rdm-text-primary">
            {entry.targetColumn}
          </span>
        </div>
        {entry.type === 'changed' && (
          <div className="flex items-center gap-2 mt-1 text-xs">
            <Badge variant="error" size="sm">
              {entry.oldTransform || 'direct'}
            </Badge>
            <ArrowRight className="h-2.5 w-2.5 text-rdm-text-muted" />
            <Badge variant="success" size="sm">
              {entry.newTransform || 'direct'}
            </Badge>
          </div>
        )}
      </div>
      <Badge
        variant={
          entry.type === 'added'
            ? 'success'
            : entry.type === 'removed'
              ? 'error'
              : 'warning'
        }
        size="sm"
      >
        {entry.type}
      </Badge>
    </div>
  );
}
