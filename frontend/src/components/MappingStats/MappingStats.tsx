'use client';

import { useMemo } from 'react';
import { cn } from '@/utils/cn';
import { Card, CardHeader, CardBody } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import type { SchemaColumn, CanvasEdge } from '@/types/mapping';
import {
  CheckCircle2,
  AlertTriangle,
  XCircle,
  BarChart3,
  AlertOctagon,
} from 'lucide-react';

interface MappingStatsProps {
  sourceColumns: SchemaColumn[];
  targetColumns: SchemaColumn[];
  edges: CanvasEdge[];
  className?: string;
}

interface TypeMismatch {
  sourceColumn: string;
  sourceType: string;
  targetColumn: string;
  targetType: string;
  edgeId: string;
}

export function MappingStats({
  sourceColumns,
  targetColumns,
  edges,
  className,
}: MappingStatsProps) {
  const stats = useMemo(() => {
    const mappedSourceCols = new Set(
      edges.map((e) => e.source_handle?.replace('source-', '') || ''),
    );
    const mappedTargetCols = new Set(
      edges.map((e) => e.target_handle?.replace('target-', '') || ''),
    );

    const unmappedSource = sourceColumns.filter(
      (c) => !mappedSourceCols.has(c.name),
    );
    const unmappedTarget = targetColumns.filter(
      (c) => !mappedTargetCols.has(c.name),
    );
    const unmappedRequired = unmappedTarget.filter((c) => !c.nullable);

    const sourcePercent =
      sourceColumns.length > 0
        ? Math.round(
            ((sourceColumns.length - unmappedSource.length) /
              sourceColumns.length) *
              100,
          )
        : 0;

    const targetPercent =
      targetColumns.length > 0
        ? Math.round(
            ((targetColumns.length - unmappedTarget.length) /
              targetColumns.length) *
              100,
          )
        : 0;

    // Detect type mismatches
    const mismatches: TypeMismatch[] = [];
    for (const edge of edges) {
      const srcName = edge.source_handle?.replace(/^source-.*?-/, '') || '';
      const tgtName = edge.target_handle?.replace(/^target-.*?-/, '') || '';
      const srcCol = sourceColumns.find((c) => c.name === srcName);
      const tgtCol = targetColumns.find((c) => c.name === tgtName);

      if (srcCol && tgtCol) {
        const srcBase = srcCol.type.toLowerCase().replace(/\(.*\)/, '');
        const tgtBase = tgtCol.type.toLowerCase().replace(/\(.*\)/, '');
        if (srcBase !== tgtBase) {
          mismatches.push({
            sourceColumn: srcCol.name,
            sourceType: srcCol.type,
            targetColumn: tgtCol.name,
            targetType: tgtCol.type,
            edgeId: edge.id,
          });
        }
      }
    }

    return {
      totalEdges: edges.length,
      sourcePercent,
      targetPercent,
      unmappedSource,
      unmappedTarget,
      unmappedRequired,
      mismatches,
    };
  }, [sourceColumns, targetColumns, edges]);

  const overallHealth =
    stats.unmappedRequired.length > 0
      ? 'error'
      : stats.mismatches.length > 0
        ? 'warning'
        : stats.targetPercent === 100
          ? 'success'
          : 'info';

  return (
    <div className={cn('space-y-4', className)}>
      {/* Overview cards */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard
          label="Mappings"
          value={stats.totalEdges}
          icon={<BarChart3 className="h-5 w-5" />}
          variant="info"
        />
        <StatCard
          label="Source Coverage"
          value={`${stats.sourcePercent}%`}
          icon={<CheckCircle2 className="h-5 w-5" />}
          variant={stats.sourcePercent === 100 ? 'success' : 'info'}
        />
        <StatCard
          label="Target Coverage"
          value={`${stats.targetPercent}%`}
          icon={<CheckCircle2 className="h-5 w-5" />}
          variant={stats.targetPercent === 100 ? 'success' : 'warning'}
        />
        <StatCard
          label="Type Mismatches"
          value={stats.mismatches.length}
          icon={<AlertTriangle className="h-5 w-5" />}
          variant={stats.mismatches.length > 0 ? 'warning' : 'success'}
        />
      </div>

      {/* Progress bar */}
      <Card>
        <CardBody>
          <div className="space-y-3">
            <div className="flex items-center justify-between text-sm">
              <span className="text-rdm-text-muted">Target field coverage</span>
              <Badge variant={overallHealth} size="sm" dot>
                {stats.targetPercent}%
              </Badge>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-rdm-bg-light">
              <div
                className={cn(
                  'h-full rounded-full transition-all duration-500',
                  overallHealth === 'success' && 'bg-rdm-success',
                  overallHealth === 'warning' && 'bg-rdm-warning',
                  overallHealth === 'error' && 'bg-rdm-error',
                  overallHealth === 'info' && 'bg-rdm-primary',
                )}
                style={{ width: `${stats.targetPercent}%` }}
              />
            </div>
          </div>
        </CardBody>
      </Card>

      {/* Unmapped required fields */}
      {stats.unmappedRequired.length > 0 && (
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <XCircle className="h-4 w-4 text-rdm-error" />
              <h3 className="text-sm font-semibold text-rdm-text-primary">
                Unmapped Required Fields
              </h3>
              <Badge variant="error" size="sm">
                {stats.unmappedRequired.length}
              </Badge>
            </div>
          </CardHeader>
          <CardBody>
            <div className="space-y-1.5">
              {stats.unmappedRequired.map((col) => (
                <div
                  key={col.name}
                  className="flex items-center justify-between rounded-lg bg-rdm-error/5 border border-rdm-error/20 px-3 py-2"
                >
                  <span className="text-sm font-medium text-rdm-text-primary">
                    {col.name}
                  </span>
                  <Badge variant="error" size="sm">
                    {col.type}
                  </Badge>
                </div>
              ))}
            </div>
          </CardBody>
        </Card>
      )}

      {/* Unmapped optional target fields */}
      {stats.unmappedTarget.filter((c) => c.nullable).length > 0 && (
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <AlertOctagon className="h-4 w-4 text-rdm-text-muted" />
              <h3 className="text-sm font-semibold text-rdm-text-primary">
                Unmapped Optional Fields
              </h3>
              <Badge variant="neutral" size="sm">
                {stats.unmappedTarget.filter((c) => c.nullable).length}
              </Badge>
            </div>
          </CardHeader>
          <CardBody>
            <div className="flex flex-wrap gap-2">
              {stats.unmappedTarget
                .filter((c) => c.nullable)
                .map((col) => (
                  <Badge key={col.name} variant="neutral" size="sm">
                    {col.name}
                  </Badge>
                ))}
            </div>
          </CardBody>
        </Card>
      )}

      {/* Type mismatches */}
      {stats.mismatches.length > 0 && (
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-rdm-warning" />
              <h3 className="text-sm font-semibold text-rdm-text-primary">
                Type Mismatches
              </h3>
              <Badge variant="warning" size="sm">
                {stats.mismatches.length}
              </Badge>
            </div>
          </CardHeader>
          <CardBody>
            <div className="space-y-2">
              {stats.mismatches.map((m) => (
                <div
                  key={m.edgeId}
                  className="flex items-center gap-2 rounded-lg bg-rdm-warning/5 border border-rdm-warning/20 px-3 py-2 text-sm"
                >
                  <span className="text-rdm-text-primary">{m.sourceColumn}</span>
                  <Badge variant="info" size="sm">{m.sourceType}</Badge>
                  <span className="text-rdm-text-muted">to</span>
                  <span className="text-rdm-text-primary">{m.targetColumn}</span>
                  <Badge variant="warning" size="sm">{m.targetType}</Badge>
                </div>
              ))}
            </div>
          </CardBody>
        </Card>
      )}
    </div>
  );
}

function StatCard({
  label,
  value,
  icon,
  variant,
}: {
  label: string;
  value: string | number;
  icon: React.ReactNode;
  variant: 'info' | 'success' | 'warning' | 'error';
}) {
  const bgColors = {
    info: 'bg-rdm-primary/10 text-rdm-primary',
    success: 'bg-rdm-success/10 text-rdm-success',
    warning: 'bg-rdm-warning/10 text-rdm-warning',
    error: 'bg-rdm-error/10 text-rdm-error',
  };

  return (
    <Card>
      <CardBody>
        <div className="flex items-center gap-3">
          <div className={cn('rounded-lg p-2', bgColors[variant])}>
            {icon}
          </div>
          <div>
            <p className="text-2xl font-bold text-rdm-text-primary">{value}</p>
            <p className="text-xs text-rdm-text-muted">{label}</p>
          </div>
        </div>
      </CardBody>
    </Card>
  );
}
