/**
 * SchemaDiff — Visual schema comparison with color-coded changes.
 *
 * Shows side-by-side schema comparison with:
 *   - Green: added tables/columns
 *   - Red: removed tables/columns
 *   - Yellow: modified columns (type change, constraint change)
 *
 * Features:
 *   - Side-by-side layout (before / after)
 *   - Collapsible table sections
 *   - Column-level diff with type annotations
 *   - Summary stats (added, removed, modified counts)
 */

import React, { useMemo, useState } from 'react';

// ── Types ─────────────────────────────────────────────────────────────────────

interface ColumnDef {
  name: string;
  type: string;
  nullable: boolean;
  isPrimaryKey: boolean;
  isForeignKey: boolean;
  defaultValue?: string;
}

interface TableDef {
  name: string;
  schema: string;
  columns: ColumnDef[];
}

type ChangeType = 'added' | 'removed' | 'modified' | 'unchanged';

interface ColumnDiff {
  column: ColumnDef;
  changeType: ChangeType;
  oldColumn?: ColumnDef;
  changes?: string[]; // e.g., ["type: INT → VARCHAR", "nullable: false → true"]
}

interface TableDiff {
  tableName: string;
  changeType: ChangeType;
  columns: ColumnDiff[];
}

interface SchemaDiffProps {
  before: TableDef[];
  after: TableDef[];
  title?: string;
  className?: string;
}

// ── Diff Logic ────────────────────────────────────────────────────────────────

function computeTableDiffs(before: TableDef[], after: TableDef[]): TableDiff[] {
  const beforeMap = new Map(before.map((t) => [t.name, t]));
  const afterMap = new Map(after.map((t) => [t.name, t]));
  const diffs: TableDiff[] = [];

  // Added tables
  for (const [name, table] of afterMap) {
    if (!beforeMap.has(name)) {
      diffs.push({
        tableName: name,
        changeType: 'added',
        columns: table.columns.map((c) => ({ column: c, changeType: 'added' })),
      });
    }
  }

  // Removed tables
  for (const [name, table] of beforeMap) {
    if (!afterMap.has(name)) {
      diffs.push({
        tableName: name,
        changeType: 'removed',
        columns: table.columns.map((c) => ({ column: c, changeType: 'removed' })),
      });
    }
  }

  // Modified tables
  for (const [name, beforeTable] of beforeMap) {
    const afterTable = afterMap.get(name);
    if (!afterTable) continue;

    const colDiffs = computeColumnDiffs(beforeTable.columns, afterTable.columns);
    const hasChanges = colDiffs.some((d) => d.changeType !== 'unchanged');

    diffs.push({
      tableName: name,
      changeType: hasChanges ? 'modified' : 'unchanged',
      columns: colDiffs,
    });
  }

  return diffs.sort((a, b) => {
    const order: Record<ChangeType, number> = { removed: 0, modified: 1, added: 2, unchanged: 3 };
    return order[a.changeType] - order[b.changeType];
  });
}

function computeColumnDiffs(before: ColumnDef[], after: ColumnDef[]): ColumnDiff[] {
  const beforeMap = new Map(before.map((c) => [c.name, c]));
  const afterMap = new Map(after.map((c) => [c.name, c]));
  const diffs: ColumnDiff[] = [];

  for (const [name, col] of afterMap) {
    if (!beforeMap.has(name)) {
      diffs.push({ column: col, changeType: 'added' });
    }
  }

  for (const [name, col] of beforeMap) {
    if (!afterMap.has(name)) {
      diffs.push({ column: col, changeType: 'removed' });
    }
  }

  for (const [name, oldCol] of beforeMap) {
    const newCol = afterMap.get(name);
    if (!newCol) continue;

    const changes: string[] = [];
    if (oldCol.type !== newCol.type) changes.push(`type: ${oldCol.type} → ${newCol.type}`);
    if (oldCol.nullable !== newCol.nullable) changes.push(`nullable: ${oldCol.nullable} → ${newCol.nullable}`);
    if (oldCol.isPrimaryKey !== newCol.isPrimaryKey) changes.push(`PK: ${oldCol.isPrimaryKey} → ${newCol.isPrimaryKey}`);

    diffs.push({
      column: newCol,
      changeType: changes.length > 0 ? 'modified' : 'unchanged',
      oldColumn: oldCol,
      changes,
    });
  }

  return diffs;
}

// ── Styling ───────────────────────────────────────────────────────────────────

const CHANGE_COLORS: Record<ChangeType, { bg: string; text: string; badge: string }> = {
  added: { bg: 'bg-green-50', text: 'text-green-800', badge: 'bg-green-100 text-green-700' },
  removed: { bg: 'bg-red-50', text: 'text-red-800', badge: 'bg-red-100 text-red-700' },
  modified: { bg: 'bg-yellow-50', text: 'text-yellow-800', badge: 'bg-yellow-100 text-yellow-700' },
  unchanged: { bg: 'bg-white', text: 'text-gray-700', badge: 'bg-gray-100 text-gray-500' },
};

// ── Component ─────────────────────────────────────────────────────────────────

export const SchemaDiff: React.FC<SchemaDiffProps> = ({
  before,
  after,
  title = 'Schema Diff',
  className = '',
}) => {
  const [expandedTables, setExpandedTables] = useState<Set<string>>(new Set());
  const [showUnchanged, setShowUnchanged] = useState(false);

  const diffs = useMemo(() => computeTableDiffs(before, after), [before, after]);

  const summary = useMemo(() => {
    const counts = { added: 0, removed: 0, modified: 0, unchanged: 0 };
    diffs.forEach((d) => counts[d.changeType]++);
    return counts;
  }, [diffs]);

  const toggleTable = (name: string) => {
    setExpandedTables((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };

  const visibleDiffs = showUnchanged ? diffs : diffs.filter((d) => d.changeType !== 'unchanged');

  /**
   * TODO: Add syntax-highlighted SQL DDL view toggle.
   * TODO: Add "Apply migration" button that generates ALTER statements.
   * TODO: Add search/filter within diff results.
   * TODO: Add export diff as JSON or markdown.
   * TODO: Support comparing two commits from VersioningService.
   */

  return (
    <div className={`schema-diff ${className}`}>
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-lg font-semibold text-gray-900">{title}</h2>
        <div className="flex items-center gap-3 text-sm">
          <span className="px-2 py-1 bg-green-100 text-green-700 rounded">+{summary.added} added</span>
          <span className="px-2 py-1 bg-red-100 text-red-700 rounded">-{summary.removed} removed</span>
          <span className="px-2 py-1 bg-yellow-100 text-yellow-700 rounded">~{summary.modified} modified</span>
          <label className="flex items-center gap-1 text-gray-500 cursor-pointer">
            <input
              type="checkbox"
              checked={showUnchanged}
              onChange={(e) => setShowUnchanged(e.target.checked)}
            />
            Show unchanged
          </label>
        </div>
      </div>

      {/* Table diffs */}
      <div className="space-y-2">
        {visibleDiffs.map((tableDiff) => {
          const colors = CHANGE_COLORS[tableDiff.changeType];
          const isExpanded = expandedTables.has(tableDiff.tableName);

          return (
            <div key={tableDiff.tableName} className={`border rounded-lg ${colors.bg}`}>
              <button
                onClick={() => toggleTable(tableDiff.tableName)}
                className={`w-full flex items-center justify-between px-4 py-2 text-left ${colors.text}`}
              >
                <span className="font-medium">{tableDiff.tableName}</span>
                <div className="flex items-center gap-2">
                  <span className={`text-xs px-2 py-0.5 rounded ${colors.badge}`}>
                    {tableDiff.changeType}
                  </span>
                  <span className="text-xs text-gray-400">
                    {tableDiff.columns.length} columns {isExpanded ? '▼' : '▶'}
                  </span>
                </div>
              </button>

              {isExpanded && (
                <div className="px-4 pb-3">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-xs text-gray-500 border-b">
                        <th className="text-left py-1">Column</th>
                        <th className="text-left py-1">Type</th>
                        <th className="text-left py-1">Nullable</th>
                        <th className="text-left py-1">Change</th>
                      </tr>
                    </thead>
                    <tbody>
                      {tableDiff.columns.map((colDiff) => {
                        const cc = CHANGE_COLORS[colDiff.changeType];
                        return (
                          <tr key={colDiff.column.name} className={cc.bg}>
                            <td className={`py-1 ${cc.text}`}>
                              {colDiff.column.isPrimaryKey && <span title="Primary Key">PK </span>}
                              {colDiff.column.isForeignKey && <span title="Foreign Key">FK </span>}
                              {colDiff.column.name}
                            </td>
                            <td className="py-1 text-gray-600 font-mono text-xs">
                              {colDiff.column.type}
                            </td>
                            <td className="py-1 text-gray-500">
                              {colDiff.column.nullable ? 'YES' : 'NO'}
                            </td>
                            <td className="py-1">
                              {colDiff.changes && colDiff.changes.length > 0 && (
                                <ul className="text-xs text-yellow-700">
                                  {colDiff.changes.map((c, i) => (
                                    <li key={i}>{c}</li>
                                  ))}
                                </ul>
                              )}
                              {!colDiff.changes?.length && (
                                <span className={`text-xs ${cc.badge} px-1.5 py-0.5 rounded`}>
                                  {colDiff.changeType}
                                </span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {visibleDiffs.length === 0 && (
        <div className="text-center py-8 text-gray-400">No schema changes detected.</div>
      )}
    </div>
  );
};

export default SchemaDiff;
