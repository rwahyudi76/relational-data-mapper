'use client';

import { useState, useMemo } from 'react';
import { cn } from '@/utils/cn';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Card, CardHeader, CardBody } from '@/components/ui/Card';
import { Spinner } from '@/components/ui/Spinner';
import {
  ChevronUp,
  ChevronDown,
  Filter,
  Search,
  TableProperties,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
} from 'lucide-react';

interface DataPreviewProps {
  columns: { name: string; type: string }[];
  rows: Record<string, unknown>[];
  totalRows: number;
  page: number;
  perPage: number;
  onPageChange: (page: number) => void;
  isLoading?: boolean;
  className?: string;
}

type SortDir = 'asc' | 'desc' | null;

function typeVariant(type: string): 'info' | 'success' | 'warning' | 'neutral' {
  const lower = type.toLowerCase();
  if (['int', 'integer', 'bigint', 'float', 'double', 'decimal', 'numeric'].some((t) => lower.includes(t))) return 'info';
  if (['varchar', 'text', 'char', 'string'].some((t) => lower.includes(t))) return 'success';
  if (['date', 'time', 'timestamp', 'datetime'].some((t) => lower.includes(t))) return 'warning';
  return 'neutral';
}

export function DataPreview({
  columns,
  rows,
  totalRows,
  page,
  perPage,
  onPageChange,
  isLoading = false,
  className,
}: DataPreviewProps) {
  const [sortColumn, setSortColumn] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<SortDir>(null);
  const [filterColumn, setFilterColumn] = useState<string | null>(null);
  const [filterValue, setFilterValue] = useState('');

  const handleSort = (colName: string) => {
    if (sortColumn === colName) {
      setSortDir(sortDir === 'asc' ? 'desc' : sortDir === 'desc' ? null : 'asc');
      if (sortDir === 'desc') setSortColumn(null);
    } else {
      setSortColumn(colName);
      setSortDir('asc');
    }
  };

  const displayRows = useMemo(() => {
    let result = [...rows];

    if (filterColumn && filterValue.trim()) {
      const q = filterValue.toLowerCase();
      result = result.filter((row) => {
        const val = row[filterColumn];
        return val != null && String(val).toLowerCase().includes(q);
      });
    }

    if (sortColumn && sortDir) {
      result.sort((a, b) => {
        const aVal = a[sortColumn] ?? '';
        const bVal = b[sortColumn] ?? '';
        const cmp = String(aVal).localeCompare(String(bVal), undefined, {
          numeric: true,
        });
        return sortDir === 'asc' ? cmp : -cmp;
      });
    }

    return result;
  }, [rows, sortColumn, sortDir, filterColumn, filterValue]);

  const totalPages = Math.ceil(totalRows / perPage);

  return (
    <Card className={className}>
      <CardHeader>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <TableProperties className="h-4 w-4 text-rdm-primary" />
            <h3 className="text-sm font-semibold text-rdm-text-primary">
              Data Preview
            </h3>
            <Badge variant="neutral" size="sm">
              {totalRows.toLocaleString()} rows
            </Badge>
          </div>

          {filterColumn && (
            <div className="flex items-center gap-2">
              <Badge variant="info" size="sm">
                Filter: {filterColumn}
              </Badge>
              <Input
                value={filterValue}
                onChange={(e) => setFilterValue(e.target.value)}
                placeholder="Filter value..."
                className="h-7 w-40 text-xs"
                leftIcon={<Search className="h-3 w-3" />}
              />
              <button
                onClick={() => {
                  setFilterColumn(null);
                  setFilterValue('');
                }}
                className="text-xs text-rdm-text-muted hover:text-rdm-error transition-colors"
              >
                Clear
              </button>
            </div>
          )}
        </div>
      </CardHeader>
      <CardBody className="p-0">
        {isLoading ? (
          <div className="flex items-center justify-center py-16">
            <Spinner label="Loading preview data..." />
          </div>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-rdm-bg-light">
                    <th className="sticky left-0 z-10 bg-rdm-bg-surface px-4 py-2.5 text-left text-xs font-medium text-rdm-text-muted w-12">
                      #
                    </th>
                    {columns.map((col) => (
                      <th
                        key={col.name}
                        className="group px-4 py-2.5 text-left cursor-pointer hover:bg-rdm-bg-light/50 transition-colors"
                        onClick={() => handleSort(col.name)}
                      >
                        <div className="flex items-center gap-2">
                          <div className="flex flex-col">
                            <span className="text-xs font-semibold text-rdm-text-primary whitespace-nowrap">
                              {col.name}
                            </span>
                            <Badge variant={typeVariant(col.type)} size="sm" className="w-fit mt-0.5">
                              {col.type}
                            </Badge>
                          </div>
                          <div className="flex flex-col items-center">
                            {sortColumn === col.name && sortDir === 'asc' ? (
                              <ChevronUp className="h-3 w-3 text-rdm-primary" />
                            ) : sortColumn === col.name && sortDir === 'desc' ? (
                              <ChevronDown className="h-3 w-3 text-rdm-primary" />
                            ) : (
                              <ChevronUp className="h-3 w-3 text-rdm-text-muted/30 group-hover:text-rdm-text-muted" />
                            )}
                          </div>
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              setFilterColumn(
                                filterColumn === col.name ? null : col.name,
                              );
                              setFilterValue('');
                            }}
                            className={cn(
                              'rounded p-0.5 transition-colors',
                              filterColumn === col.name
                                ? 'text-rdm-primary'
                                : 'text-rdm-text-muted/30 group-hover:text-rdm-text-muted hover:text-rdm-primary',
                            )}
                          >
                            <Filter className="h-3 w-3" />
                          </button>
                        </div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {displayRows.map((row, rowIdx) => (
                    <tr
                      key={rowIdx}
                      className="border-b border-rdm-bg-light/50 hover:bg-rdm-bg-light/30 transition-colors"
                    >
                      <td className="sticky left-0 z-10 bg-rdm-bg-surface px-4 py-2 text-xs text-rdm-text-muted">
                        {(page - 1) * perPage + rowIdx + 1}
                      </td>
                      {columns.map((col) => {
                        const value = row[col.name];
                        const isNull = value === null || value === undefined;
                        return (
                          <td
                            key={col.name}
                            className="px-4 py-2 text-xs whitespace-nowrap max-w-[200px] truncate"
                          >
                            {isNull ? (
                              <span className="italic text-rdm-text-muted/50">
                                NULL
                              </span>
                            ) : (
                              <span className="text-rdm-text-primary">
                                {String(value)}
                              </span>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Pagination */}
            <div className="flex items-center justify-between border-t border-rdm-bg-light px-4 py-3">
              <p className="text-xs text-rdm-text-muted">
                Showing {(page - 1) * perPage + 1} -{' '}
                {Math.min(page * perPage, totalRows)} of{' '}
                {totalRows.toLocaleString()}
              </p>
              <div className="flex items-center gap-1">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => onPageChange(1)}
                  disabled={page === 1}
                >
                  <ChevronsLeft className="h-3.5 w-3.5" />
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => onPageChange(page - 1)}
                  disabled={page === 1}
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                </Button>
                <span className="px-3 text-xs text-rdm-text-muted">
                  {page} / {totalPages}
                </span>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => onPageChange(page + 1)}
                  disabled={page === totalPages}
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => onPageChange(totalPages)}
                  disabled={page === totalPages}
                >
                  <ChevronsRight className="h-3.5 w-3.5" />
                </Button>
              </div>
            </div>
          </>
        )}
      </CardBody>
    </Card>
  );
}
