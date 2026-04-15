'use client';

import { useState, useMemo } from 'react';
import { cn } from '@/utils/cn';
import { Card, CardHeader, CardBody } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { EmptyState } from '@/components/ui/EmptyState';
import {
  AlertTriangle,
  Search,
  ChevronDown,
  ChevronUp,
  Download,
  Copy,
  Check,
  XCircle,
} from 'lucide-react';

interface JobError {
  id: string;
  row_number: number;
  column: string;
  error_type: 'type_mismatch' | 'null_violation' | 'constraint' | 'validation' | 'transform' | 'unknown';
  message: string;
  source_value: unknown;
  expected_type?: string;
  row_data: Record<string, unknown>;
}

interface JobErrorsProps {
  errors: JobError[];
  className?: string;
}

const errorTypeLabels: Record<string, { label: string; variant: 'error' | 'warning' | 'neutral' }> = {
  type_mismatch: { label: 'Type Mismatch', variant: 'warning' },
  null_violation: { label: 'Null Violation', variant: 'error' },
  constraint: { label: 'Constraint', variant: 'error' },
  validation: { label: 'Validation', variant: 'warning' },
  transform: { label: 'Transform Error', variant: 'error' },
  unknown: { label: 'Unknown', variant: 'neutral' },
};

export function JobErrors({ errors, className }: JobErrorsProps) {
  const [search, setSearch] = useState('');
  const [expandedRow, setExpandedRow] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [typeFilter, setTypeFilter] = useState<string>('all');

  const filtered = useMemo(() => {
    let result = [...errors];

    if (typeFilter !== 'all') {
      result = result.filter((e) => e.error_type === typeFilter);
    }

    if (search.trim()) {
      const q = search.toLowerCase();
      result = result.filter(
        (e) =>
          e.message.toLowerCase().includes(q) ||
          e.column.toLowerCase().includes(q) ||
          String(e.row_number).includes(q),
      );
    }

    return result;
  }, [errors, search, typeFilter]);

  const errorTypeCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const err of errors) {
      counts[err.error_type] = (counts[err.error_type] || 0) + 1;
    }
    return counts;
  }, [errors]);

  const handleCopyRowData = async (error: JobError) => {
    try {
      await navigator.clipboard.writeText(
        JSON.stringify(error.row_data, null, 2),
      );
      setCopiedId(error.id);
      setTimeout(() => setCopiedId(null), 2000);
    } catch {
      // Silent fail
    }
  };

  const handleExportCSV = () => {
    const headers = ['Row', 'Column', 'Error Type', 'Message', 'Source Value'];
    const rows = filtered.map((e) => [
      e.row_number,
      e.column,
      e.error_type,
      `"${e.message.replace(/"/g, '""')}"`,
      `"${String(e.source_value).replace(/"/g, '""')}"`,
    ]);

    const csv = [headers.join(','), ...rows.map((r) => r.join(','))].join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'job-errors.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  if (errors.length === 0) {
    return (
      <EmptyState
        icon={<AlertTriangle className="h-8 w-8" />}
        title="No errors"
        description="This job completed without any row-level errors."
        className={className}
      />
    );
  }

  return (
    <div className={cn('space-y-4', className)}>
      {/* Error type breakdown */}
      <div className="flex flex-wrap gap-2">
        <button
          className={cn(
            'rounded-full border px-3 py-1 text-xs font-medium transition-colors',
            typeFilter === 'all'
              ? 'border-rdm-primary bg-rdm-primary/10 text-rdm-primary'
              : 'border-rdm-bg-light text-rdm-text-muted hover:border-rdm-primary/50',
          )}
          onClick={() => setTypeFilter('all')}
        >
          All ({errors.length})
        </button>
        {Object.entries(errorTypeCounts).map(([type, count]) => {
          const config = errorTypeLabels[type] || errorTypeLabels.unknown;
          return (
            <button
              key={type}
              className={cn(
                'rounded-full border px-3 py-1 text-xs font-medium transition-colors',
                typeFilter === type
                  ? 'border-rdm-primary bg-rdm-primary/10 text-rdm-primary'
                  : 'border-rdm-bg-light text-rdm-text-muted hover:border-rdm-primary/50',
              )}
              onClick={() => setTypeFilter(type)}
            >
              {config.label} ({count})
            </button>
          );
        })}
      </div>

      {/* Search and export */}
      <div className="flex items-center gap-3">
        <div className="flex-1">
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search errors..."
            leftIcon={<Search className="h-4 w-4" />}
          />
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={handleExportCSV}
          leftIcon={<Download className="h-3.5 w-3.5" />}
        >
          Export CSV
        </Button>
      </div>

      {/* Error table */}
      <Card>
        <CardBody className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-rdm-bg-light bg-rdm-bg-dark/50">
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-rdm-text-muted w-10" />
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-rdm-text-muted">
                    Row
                  </th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-rdm-text-muted">
                    Column
                  </th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-rdm-text-muted">
                    Type
                  </th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-rdm-text-muted">
                    Message
                  </th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-rdm-text-muted">
                    Value
                  </th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-rdm-text-muted w-10" />
                </tr>
              </thead>
              <tbody>
                {filtered.map((error) => {
                  const isExpanded = expandedRow === error.id;
                  const typeConfig =
                    errorTypeLabels[error.error_type] || errorTypeLabels.unknown;

                  return (
                    <ErrorRow
                      key={error.id}
                      error={error}
                      isExpanded={isExpanded}
                      typeConfig={typeConfig}
                      copiedId={copiedId}
                      onToggle={() =>
                        setExpandedRow(isExpanded ? null : error.id)
                      }
                      onCopyRow={() => handleCopyRowData(error)}
                    />
                  );
                })}
              </tbody>
            </table>
          </div>

          {filtered.length === 0 && (
            <div className="py-8 text-center text-sm text-rdm-text-muted">
              No errors matching your filters.
            </div>
          )}
        </CardBody>
      </Card>
    </div>
  );
}

function ErrorRow({
  error,
  isExpanded,
  typeConfig,
  copiedId,
  onToggle,
  onCopyRow,
}: {
  error: JobError;
  isExpanded: boolean;
  typeConfig: { label: string; variant: 'error' | 'warning' | 'neutral' };
  copiedId: string | null;
  onToggle: () => void;
  onCopyRow: () => void;
}) {
  return (
    <>
      <tr
        className={cn(
          'border-b border-rdm-bg-light/50 cursor-pointer transition-colors',
          isExpanded ? 'bg-rdm-bg-light/30' : 'hover:bg-rdm-bg-light/20',
        )}
        onClick={onToggle}
      >
        <td className="px-4 py-2.5">
          <XCircle className="h-3.5 w-3.5 text-rdm-error" />
        </td>
        <td className="px-4 py-2.5 text-rdm-text-primary font-mono">
          {error.row_number.toLocaleString()}
        </td>
        <td className="px-4 py-2.5 font-medium text-rdm-text-primary">
          {error.column}
        </td>
        <td className="px-4 py-2.5">
          <Badge variant={typeConfig.variant} size="sm">
            {typeConfig.label}
          </Badge>
        </td>
        <td className="px-4 py-2.5 text-rdm-text-muted max-w-[300px] truncate">
          {error.message}
        </td>
        <td className="px-4 py-2.5 font-mono text-xs text-rdm-text-muted max-w-[150px] truncate">
          {error.source_value != null ? String(error.source_value) : (
            <span className="italic">NULL</span>
          )}
        </td>
        <td className="px-4 py-2.5">
          {isExpanded ? (
            <ChevronUp className="h-3.5 w-3.5 text-rdm-text-muted" />
          ) : (
            <ChevronDown className="h-3.5 w-3.5 text-rdm-text-muted" />
          )}
        </td>
      </tr>

      {/* Expanded row data */}
      {isExpanded && (
        <tr className="border-b border-rdm-bg-light">
          <td colSpan={7} className="px-4 py-4 bg-rdm-bg-dark/50">
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h4 className="text-xs font-semibold text-rdm-text-primary">
                  Full Row Data (Row #{error.row_number})
                </h4>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={(e) => {
                    e.stopPropagation();
                    onCopyRow();
                  }}
                  leftIcon={
                    copiedId === error.id ? (
                      <Check className="h-3 w-3" />
                    ) : (
                      <Copy className="h-3 w-3" />
                    )
                  }
                >
                  {copiedId === error.id ? 'Copied' : 'Copy JSON'}
                </Button>
              </div>
              <div className="overflow-x-auto rounded-lg border border-rdm-bg-light">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-rdm-bg-light">
                      {Object.keys(error.row_data).map((key) => (
                        <th
                          key={key}
                          className={cn(
                            'px-3 py-1.5 text-left font-medium',
                            key === error.column
                              ? 'text-rdm-error bg-rdm-error/5'
                              : 'text-rdm-text-muted',
                          )}
                        >
                          {key}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      {Object.entries(error.row_data).map(([key, value]) => (
                        <td
                          key={key}
                          className={cn(
                            'px-3 py-1.5 font-mono whitespace-nowrap',
                            key === error.column
                              ? 'text-rdm-error font-semibold bg-rdm-error/5'
                              : 'text-rdm-text-primary',
                          )}
                        >
                          {value != null ? String(value) : (
                            <span className="italic text-rdm-text-muted/50">NULL</span>
                          )}
                        </td>
                      ))}
                    </tr>
                  </tbody>
                </table>
              </div>

              {error.expected_type && (
                <p className="text-xs text-rdm-text-muted">
                  Expected type:{' '}
                  <Badge variant="info" size="sm">
                    {error.expected_type}
                  </Badge>
                  , got:{' '}
                  <Badge variant="error" size="sm">
                    {typeof error.source_value}
                  </Badge>
                </p>
              )}
            </div>
          </td>
        </tr>
      )}
    </>
  );
}
