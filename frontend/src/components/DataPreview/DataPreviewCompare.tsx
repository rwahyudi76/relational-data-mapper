'use client';

import { useState } from 'react';
import { cn } from '@/utils/cn';
import { Badge } from '@/components/ui/Badge';
import { Card, CardHeader, CardBody } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { ArrowRight, Columns, Eye } from 'lucide-react';

interface DataPreviewCompareProps {
  sourceColumns: { name: string; type: string }[];
  targetColumns: { name: string; type: string }[];
  sourceRows: Record<string, unknown>[];
  targetRows: Record<string, unknown>[];
  mappings: { source: string; target: string }[];
  className?: string;
}

function typeVariant(type: string): 'info' | 'success' | 'warning' | 'neutral' {
  const lower = type.toLowerCase();
  if (['int', 'integer', 'bigint', 'float', 'double', 'decimal', 'numeric'].some((t) => lower.includes(t))) return 'info';
  if (['varchar', 'text', 'char', 'string'].some((t) => lower.includes(t))) return 'success';
  if (['date', 'time', 'timestamp', 'datetime'].some((t) => lower.includes(t))) return 'warning';
  return 'neutral';
}

export function DataPreviewCompare({
  sourceColumns,
  targetColumns,
  sourceRows,
  targetRows,
  mappings,
  className,
}: DataPreviewCompareProps) {
  const [viewMode, setViewMode] = useState<'side-by-side' | 'inline'>('side-by-side');
  const [highlightedRow, setHighlightedRow] = useState<number | null>(null);

  const maxRows = Math.max(sourceRows.length, targetRows.length);

  return (
    <Card className={className}>
      <CardHeader>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Columns className="h-4 w-4 text-rdm-primary" />
            <h3 className="text-sm font-semibold text-rdm-text-primary">
              Before / After Comparison
            </h3>
            <Badge variant="neutral" size="sm">
              {maxRows} rows
            </Badge>
          </div>
          <div className="flex items-center gap-1 rounded-lg border border-rdm-bg-light p-1">
            <button
              className={cn(
                'rounded-md px-2.5 py-1 text-xs font-medium transition-colors',
                viewMode === 'side-by-side'
                  ? 'bg-rdm-primary/10 text-rdm-primary'
                  : 'text-rdm-text-muted hover:text-rdm-text-primary',
              )}
              onClick={() => setViewMode('side-by-side')}
            >
              <Columns className="inline h-3 w-3 mr-1" />
              Side by Side
            </button>
            <button
              className={cn(
                'rounded-md px-2.5 py-1 text-xs font-medium transition-colors',
                viewMode === 'inline'
                  ? 'bg-rdm-primary/10 text-rdm-primary'
                  : 'text-rdm-text-muted hover:text-rdm-text-primary',
              )}
              onClick={() => setViewMode('inline')}
            >
              <Eye className="inline h-3 w-3 mr-1" />
              Inline
            </button>
          </div>
        </div>
      </CardHeader>
      <CardBody className="p-0">
        {viewMode === 'side-by-side' ? (
          <div className="grid grid-cols-2 divide-x divide-rdm-bg-light">
            {/* Source side */}
            <div className="overflow-x-auto">
              <div className="px-4 py-2 border-b border-rdm-bg-light bg-rdm-primary/5">
                <Badge variant="info" size="sm" dot>Source (Before)</Badge>
              </div>
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-rdm-bg-light">
                    {sourceColumns.map((col) => (
                      <th
                        key={col.name}
                        className="px-3 py-2 text-left font-medium text-rdm-text-muted whitespace-nowrap"
                      >
                        <div>
                          <span>{col.name}</span>
                          <Badge
                            variant={typeVariant(col.type)}
                            size="sm"
                            className="ml-1"
                          >
                            {col.type}
                          </Badge>
                        </div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {sourceRows.map((row, idx) => (
                    <tr
                      key={idx}
                      className={cn(
                        'border-b border-rdm-bg-light/50 transition-colors',
                        highlightedRow === idx && 'bg-rdm-primary/10',
                      )}
                      onMouseEnter={() => setHighlightedRow(idx)}
                      onMouseLeave={() => setHighlightedRow(null)}
                    >
                      {sourceColumns.map((col) => (
                        <td
                          key={col.name}
                          className="px-3 py-1.5 whitespace-nowrap max-w-[160px] truncate text-rdm-text-primary"
                        >
                          {row[col.name] != null
                            ? String(row[col.name])
                            : <span className="italic text-rdm-text-muted/50">NULL</span>}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Target side */}
            <div className="overflow-x-auto">
              <div className="px-4 py-2 border-b border-rdm-bg-light bg-rdm-success/5">
                <Badge variant="success" size="sm" dot>Target (After)</Badge>
              </div>
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-rdm-bg-light">
                    {targetColumns.map((col) => (
                      <th
                        key={col.name}
                        className="px-3 py-2 text-left font-medium text-rdm-text-muted whitespace-nowrap"
                      >
                        <div>
                          <span>{col.name}</span>
                          <Badge
                            variant={typeVariant(col.type)}
                            size="sm"
                            className="ml-1"
                          >
                            {col.type}
                          </Badge>
                        </div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {targetRows.map((row, idx) => (
                    <tr
                      key={idx}
                      className={cn(
                        'border-b border-rdm-bg-light/50 transition-colors',
                        highlightedRow === idx && 'bg-rdm-success/10',
                      )}
                      onMouseEnter={() => setHighlightedRow(idx)}
                      onMouseLeave={() => setHighlightedRow(null)}
                    >
                      {targetColumns.map((col) => {
                        const mapping = mappings.find((m) => m.target === col.name);
                        const sourceVal = mapping
                          ? sourceRows[idx]?.[mapping.source]
                          : undefined;
                        const targetVal = row[col.name];
                        const isChanged =
                          sourceVal !== undefined &&
                          String(sourceVal) !== String(targetVal);

                        return (
                          <td
                            key={col.name}
                            className={cn(
                              'px-3 py-1.5 whitespace-nowrap max-w-[160px] truncate',
                              isChanged
                                ? 'text-rdm-success font-medium bg-rdm-success/5'
                                : 'text-rdm-text-primary',
                            )}
                          >
                            {targetVal != null
                              ? String(targetVal)
                              : <span className="italic text-rdm-text-muted/50">NULL</span>}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : (
          /* Inline mode */
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-rdm-bg-light">
                  <th className="px-3 py-2 text-left font-medium text-rdm-text-muted w-8">#</th>
                  {mappings.map((m) => (
                    <th key={m.target} className="px-3 py-2 text-left">
                      <div className="flex items-center gap-1 text-rdm-text-muted">
                        <span className="font-medium">{m.source}</span>
                        <ArrowRight className="h-2.5 w-2.5" />
                        <span className="font-medium">{m.target}</span>
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {Array.from({ length: maxRows }).map((_, idx) => (
                  <tr
                    key={idx}
                    className="border-b border-rdm-bg-light/50 hover:bg-rdm-bg-light/30 transition-colors"
                  >
                    <td className="px-3 py-1.5 text-rdm-text-muted">{idx + 1}</td>
                    {mappings.map((m) => {
                      const srcVal = sourceRows[idx]?.[m.source];
                      const tgtVal = targetRows[idx]?.[m.target];
                      const changed =
                        srcVal !== undefined &&
                        tgtVal !== undefined &&
                        String(srcVal) !== String(tgtVal);
                      return (
                        <td key={m.target} className="px-3 py-1.5">
                          <div className="flex items-center gap-2">
                            <span className="text-rdm-text-muted line-through">
                              {srcVal != null ? String(srcVal) : 'NULL'}
                            </span>
                            {changed && (
                              <>
                                <ArrowRight className="h-2.5 w-2.5 text-rdm-success" />
                                <span className="font-medium text-rdm-success">
                                  {tgtVal != null ? String(tgtVal) : 'NULL'}
                                </span>
                              </>
                            )}
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardBody>
    </Card>
  );
}
