'use client';

import { useState, useMemo, useCallback, useRef, useEffect } from 'react';
import { cn } from '@/utils/cn';
import { Badge } from '@/components/ui/Badge';
import type { SchemaColumn } from '@/types/mapping';
import { Search, X, ArrowRight, Hash, Type, Calendar } from 'lucide-react';

interface ColumnEntry {
  name: string;
  type: string;
  table: string;
  side: 'source' | 'target';
  nullable: boolean;
  primary_key: boolean;
}

interface ColumnSearchProps {
  sourceColumns: { table: string; columns: SchemaColumn[] }[];
  targetColumns: { table: string; columns: SchemaColumn[] }[];
  onHighlightColumn: (
    table: string,
    column: string,
    side: 'source' | 'target',
  ) => void;
  onClearHighlight: () => void;
  className?: string;
}

function typeIcon(type: string) {
  const lower = type.toLowerCase();
  if (['int', 'integer', 'bigint', 'float', 'double', 'decimal', 'numeric'].some((t) => lower.includes(t))) {
    return <Hash className="h-3 w-3 text-rdm-primary" />;
  }
  if (['date', 'time', 'timestamp'].some((t) => lower.includes(t))) {
    return <Calendar className="h-3 w-3 text-rdm-warning" />;
  }
  return <Type className="h-3 w-3 text-rdm-success" />;
}

export function ColumnSearch({
  sourceColumns,
  targetColumns,
  onHighlightColumn,
  onClearHighlight,
  className,
}: ColumnSearchProps) {
  const [query, setQuery] = useState('');
  const [isOpen, setIsOpen] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  const allColumns = useMemo(() => {
    const entries: ColumnEntry[] = [];
    for (const group of sourceColumns) {
      for (const col of group.columns) {
        entries.push({
          name: col.name,
          type: col.type,
          table: group.table,
          side: 'source',
          nullable: col.nullable,
          primary_key: col.primary_key,
        });
      }
    }
    for (const group of targetColumns) {
      for (const col of group.columns) {
        entries.push({
          name: col.name,
          type: col.type,
          table: group.table,
          side: 'target',
          nullable: col.nullable,
          primary_key: col.primary_key,
        });
      }
    }
    return entries;
  }, [sourceColumns, targetColumns]);

  const results = useMemo(() => {
    if (!query.trim()) return [];
    const q = query.toLowerCase();
    return allColumns
      .filter(
        (c) =>
          c.name.toLowerCase().includes(q) ||
          c.table.toLowerCase().includes(q) ||
          c.type.toLowerCase().includes(q),
      )
      .slice(0, 20);
  }, [query, allColumns]);

  const handleSelect = useCallback(
    (entry: ColumnEntry) => {
      onHighlightColumn(entry.table, entry.name, entry.side);
      setIsOpen(false);
    },
    [onHighlightColumn],
  );

  const handleClear = useCallback(() => {
    setQuery('');
    onClearHighlight();
    inputRef.current?.focus();
  }, [onClearHighlight]);

  // Close on click outside
  useEffect(() => {
    const handleClick = (e: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setIsOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClick);
    return () => document.removeEventListener('mousedown', handleClick);
  }, []);

  // Keyboard shortcut to open
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
        e.preventDefault();
        setIsOpen(true);
        inputRef.current?.focus();
      }
      if (e.key === 'Escape') {
        setIsOpen(false);
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, []);

  return (
    <div ref={containerRef} className={cn('relative', className)}>
      {/* Search trigger / input */}
      <div
        className={cn(
          'flex items-center gap-2 rounded-lg border bg-rdm-bg-surface px-3 py-2 transition-all',
          isOpen
            ? 'border-rdm-primary ring-2 ring-rdm-primary/30'
            : 'border-rdm-bg-light hover:border-rdm-primary/50',
        )}
      >
        <Search className="h-4 w-4 shrink-0 text-rdm-text-muted" />
        <input
          ref={inputRef}
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            if (!isOpen) setIsOpen(true);
          }}
          onFocus={() => setIsOpen(true)}
          placeholder="Search columns... (Cmd+K)"
          className="flex-1 bg-transparent text-sm text-rdm-text-primary placeholder:text-rdm-text-muted/60 outline-none"
        />
        {query && (
          <button
            onClick={handleClear}
            className="rounded p-0.5 text-rdm-text-muted hover:bg-rdm-bg-light hover:text-rdm-text-primary transition-colors"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
        <kbd className="hidden sm:inline-flex items-center gap-0.5 rounded border border-rdm-bg-light px-1.5 py-0.5 text-[10px] text-rdm-text-muted">
          <span className="text-xs">Cmd</span>K
        </kbd>
      </div>

      {/* Results dropdown */}
      {isOpen && results.length > 0 && (
        <div
          className={cn(
            'absolute left-0 right-0 top-full z-50 mt-2 max-h-[320px] overflow-y-auto',
            'rounded-xl border border-rdm-bg-light bg-rdm-bg-surface shadow-2xl',
            'animate-fade-in',
          )}
        >
          <div className="px-3 py-2 border-b border-rdm-bg-light">
            <p className="text-xs text-rdm-text-muted">
              {results.length} result{results.length !== 1 ? 's' : ''}
            </p>
          </div>
          <div className="py-1">
            {results.map((entry, idx) => (
              <button
                key={`${entry.side}-${entry.table}-${entry.name}-${idx}`}
                className="flex w-full items-center gap-3 px-3 py-2 text-left hover:bg-rdm-bg-light transition-colors"
                onClick={() => handleSelect(entry)}
              >
                {typeIcon(entry.type)}
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="truncate text-sm font-medium text-rdm-text-primary">
                      {highlightMatch(entry.name, query)}
                    </span>
                    {entry.primary_key && (
                      <Badge variant="warning" size="sm">PK</Badge>
                    )}
                  </div>
                  <div className="flex items-center gap-1 text-xs text-rdm-text-muted">
                    <span>{entry.table}</span>
                    <ArrowRight className="h-2.5 w-2.5" />
                    <span>{entry.type}</span>
                  </div>
                </div>
                <Badge
                  variant={entry.side === 'source' ? 'info' : 'neutral'}
                  size="sm"
                >
                  {entry.side}
                </Badge>
              </button>
            ))}
          </div>
        </div>
      )}

      {/* No results */}
      {isOpen && query.trim() && results.length === 0 && (
        <div className="absolute left-0 right-0 top-full z-50 mt-2 rounded-xl border border-rdm-bg-light bg-rdm-bg-surface p-6 shadow-2xl text-center">
          <p className="text-sm text-rdm-text-muted">
            No columns matching &ldquo;{query}&rdquo;
          </p>
        </div>
      )}
    </div>
  );
}

function highlightMatch(text: string, query: string): React.ReactNode {
  if (!query.trim()) return text;
  const idx = text.toLowerCase().indexOf(query.toLowerCase());
  if (idx === -1) return text;

  return (
    <>
      {text.slice(0, idx)}
      <span className="bg-rdm-primary/20 text-rdm-primary font-semibold">
        {text.slice(idx, idx + query.length)}
      </span>
      {text.slice(idx + query.length)}
    </>
  );
}
