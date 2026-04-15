/**
 * DataProfiler — Column statistics, distribution charts, and quality score.
 *
 * Provides a visual overview of data quality and statistics for each column
 * in a selected table or dataset.
 *
 * Features:
 *   - Column-level statistics (count, nulls, distinct, min/max/avg)
 *   - Distribution histogram (top N values or numeric buckets)
 *   - Data quality score (0-100) based on completeness, uniqueness, validity
 *   - Quality issue highlights (high null %, low cardinality, type mismatches)
 *   - Sortable/filterable column list
 */

import React, { useMemo, useState } from 'react';

// ── Types ─────────────────────────────────────────────────────────────────────

interface ColumnProfile {
  name: string;
  dataType: string;
  totalCount: number;
  nullCount: number;
  distinctCount: number;
  minValue?: string | number;
  maxValue?: string | number;
  avgValue?: number;
  topValues: { value: string; count: number }[];
  qualityScore: number; // 0-100
  issues: string[];
}

interface DataProfilerProps {
  tableName: string;
  columns: ColumnProfile[];
  totalRows: number;
  lastProfiledAt?: string;
  onRefresh?: () => void;
  className?: string;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function getQualityColor(score: number): string {
  if (score >= 90) return 'text-green-600';
  if (score >= 70) return 'text-yellow-600';
  if (score >= 50) return 'text-orange-600';
  return 'text-red-600';
}

function getQualityBg(score: number): string {
  if (score >= 90) return 'bg-green-500';
  if (score >= 70) return 'bg-yellow-500';
  if (score >= 50) return 'bg-orange-500';
  return 'bg-red-500';
}

function computeOverallScore(columns: ColumnProfile[]): number {
  if (columns.length === 0) return 0;
  return Math.round(columns.reduce((sum, c) => sum + c.qualityScore, 0) / columns.length);
}

type SortField = 'name' | 'qualityScore' | 'nullCount' | 'distinctCount';

// ── Component ─────────────────────────────────────────────────────────────────

export const DataProfiler: React.FC<DataProfilerProps> = ({
  tableName,
  columns,
  totalRows,
  lastProfiledAt,
  onRefresh,
  className = '',
}) => {
  const [sortField, setSortField] = useState<SortField>('qualityScore');
  const [sortAsc, setSortAsc] = useState(true);
  const [expandedColumn, setExpandedColumn] = useState<string | null>(null);
  const [filterIssuesOnly, setFilterIssuesOnly] = useState(false);

  const overallScore = useMemo(() => computeOverallScore(columns), [columns]);

  const sortedColumns = useMemo(() => {
    let cols = [...columns];
    if (filterIssuesOnly) {
      cols = cols.filter((c) => c.issues.length > 0);
    }
    cols.sort((a, b) => {
      const aVal = a[sortField];
      const bVal = b[sortField];
      if (typeof aVal === 'string' && typeof bVal === 'string') {
        return sortAsc ? aVal.localeCompare(bVal) : bVal.localeCompare(aVal);
      }
      return sortAsc ? (aVal as number) - (bVal as number) : (bVal as number) - (aVal as number);
    });
    return cols;
  }, [columns, sortField, sortAsc, filterIssuesOnly]);

  const handleSort = (field: SortField) => {
    if (sortField === field) setSortAsc(!sortAsc);
    else { setSortField(field); setSortAsc(true); }
  };

  /**
   * TODO: Fetch profile data from /api/catalog/{table}/profile endpoint.
   * TODO: Add actual histogram chart (use Recharts or Visx).
   * TODO: Add data type distribution pie chart.
   * TODO: Add pattern detection (email, phone, UUID, etc.).
   * TODO: Add comparison with previous profile run.
   * TODO: Export profile report as PDF or CSV.
   */

  return (
    <div className={`data-profiler bg-white rounded-lg shadow ${className}`}>
      {/* Header */}
      <div className="flex items-center justify-between px-6 py-4 border-b">
        <div>
          <h2 className="text-lg font-semibold text-gray-900">{tableName}</h2>
          <p className="text-sm text-gray-500">
            {totalRows.toLocaleString()} rows &middot; {columns.length} columns
            {lastProfiledAt && ` &middot; Profiled: ${lastProfiledAt}`}
          </p>
        </div>
        <div className="flex items-center gap-4">
          {/* Overall quality score */}
          <div className="text-center">
            <div className={`text-2xl font-bold ${getQualityColor(overallScore)}`}>
              {overallScore}
            </div>
            <div className="text-xs text-gray-400">Quality Score</div>
          </div>
          {onRefresh && (
            <button
              onClick={onRefresh}
              className="px-3 py-1.5 text-sm bg-blue-50 text-blue-600 rounded hover:bg-blue-100"
            >
              Refresh
            </button>
          )}
        </div>
      </div>

      {/* Filters */}
      <div className="px-6 py-2 border-b bg-gray-50 flex items-center gap-4 text-sm">
        <label className="flex items-center gap-1.5 text-gray-600 cursor-pointer">
          <input
            type="checkbox"
            checked={filterIssuesOnly}
            onChange={(e) => setFilterIssuesOnly(e.target.checked)}
          />
          Issues only
        </label>
        <span className="text-gray-400">
          Showing {sortedColumns.length} of {columns.length} columns
        </span>
      </div>

      {/* Column table */}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-xs text-gray-500 border-b bg-gray-50">
              <th className="text-left px-6 py-2 cursor-pointer" onClick={() => handleSort('name')}>
                Column {sortField === 'name' ? (sortAsc ? '▲' : '▼') : ''}
              </th>
              <th className="text-left px-4 py-2">Type</th>
              <th className="text-right px-4 py-2 cursor-pointer" onClick={() => handleSort('nullCount')}>
                Nulls {sortField === 'nullCount' ? (sortAsc ? '▲' : '▼') : ''}
              </th>
              <th className="text-right px-4 py-2 cursor-pointer" onClick={() => handleSort('distinctCount')}>
                Distinct {sortField === 'distinctCount' ? (sortAsc ? '▲' : '▼') : ''}
              </th>
              <th className="text-left px-4 py-2">Distribution</th>
              <th className="text-center px-4 py-2 cursor-pointer" onClick={() => handleSort('qualityScore')}>
                Quality {sortField === 'qualityScore' ? (sortAsc ? '▲' : '▼') : ''}
              </th>
            </tr>
          </thead>
          <tbody>
            {sortedColumns.map((col) => {
              const nullPct = totalRows > 0 ? (col.nullCount / totalRows) * 100 : 0;
              const isExpanded = expandedColumn === col.name;

              return (
                <React.Fragment key={col.name}>
                  <tr
                    className="border-b hover:bg-gray-50 cursor-pointer"
                    onClick={() => setExpandedColumn(isExpanded ? null : col.name)}
                  >
                    <td className="px-6 py-2.5 font-medium text-gray-900">{col.name}</td>
                    <td className="px-4 py-2.5 font-mono text-xs text-gray-500">{col.dataType}</td>
                    <td className="px-4 py-2.5 text-right">
                      <span className={nullPct > 20 ? 'text-red-600' : 'text-gray-600'}>
                        {nullPct.toFixed(1)}%
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-right text-gray-600">
                      {col.distinctCount.toLocaleString()}
                    </td>
                    <td className="px-4 py-2.5">
                      {/* Mini bar chart of top values */}
                      <div className="flex gap-0.5 h-4 items-end">
                        {col.topValues.slice(0, 5).map((tv, i) => (
                          <div
                            key={i}
                            className="bg-blue-400 rounded-t"
                            style={{
                              width: '12px',
                              height: `${Math.max(4, (tv.count / totalRows) * 100)}%`,
                            }}
                            title={`${tv.value}: ${tv.count}`}
                          />
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-center">
                      <div className="inline-flex items-center gap-1.5">
                        <div className="w-12 h-1.5 bg-gray-200 rounded-full">
                          <div
                            className={`h-1.5 rounded-full ${getQualityBg(col.qualityScore)}`}
                            style={{ width: `${col.qualityScore}%` }}
                          />
                        </div>
                        <span className={`text-xs font-medium ${getQualityColor(col.qualityScore)}`}>
                          {col.qualityScore}
                        </span>
                      </div>
                    </td>
                  </tr>

                  {/* Expanded detail */}
                  {isExpanded && (
                    <tr>
                      <td colSpan={6} className="px-6 py-3 bg-gray-50">
                        <div className="grid grid-cols-3 gap-4 text-xs">
                          <div>
                            <span className="text-gray-400">Min:</span> {col.minValue ?? 'N/A'}
                          </div>
                          <div>
                            <span className="text-gray-400">Max:</span> {col.maxValue ?? 'N/A'}
                          </div>
                          <div>
                            <span className="text-gray-400">Avg:</span> {col.avgValue?.toFixed(2) ?? 'N/A'}
                          </div>
                        </div>
                        {col.issues.length > 0 && (
                          <div className="mt-2">
                            <span className="text-xs text-red-600 font-medium">Issues:</span>
                            <ul className="mt-1 text-xs text-red-500 list-disc list-inside">
                              {col.issues.map((issue, i) => (
                                <li key={i}>{issue}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
};

export default DataProfiler;
