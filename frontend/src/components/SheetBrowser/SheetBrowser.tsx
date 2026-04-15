'use client';

import { useState, useMemo } from 'react';
import { cn } from '@/utils/cn';
import { Modal } from '@/components/ui/Modal';
import { Input } from '@/components/ui/Input';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { EmptyState } from '@/components/ui/EmptyState';
import {
  Search,
  FileSpreadsheet,
  Table2,
  ChevronRight,
  CheckCircle2,
  Clock,
} from 'lucide-react';
import { formatDistanceToNow } from 'date-fns';

interface SpreadsheetFile {
  id: string;
  name: string;
  type: 'csv' | 'xls' | 'xlsx';
  uploadedAt: string;
  size: number;
  sheets: SheetInfo[];
}

interface SheetInfo {
  id: string;
  name: string;
  rowCount: number;
  columnCount: number;
}

interface SheetBrowserProps {
  isOpen: boolean;
  onClose: () => void;
  files: SpreadsheetFile[];
  onSelectSheet: (fileId: string, sheetId: string) => void;
  isLoading?: boolean;
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function SheetBrowser({
  isOpen,
  onClose,
  files,
  onSelectSheet,
  isLoading = false,
}: SheetBrowserProps) {
  const [search, setSearch] = useState('');
  const [expandedFile, setExpandedFile] = useState<string | null>(null);
  const [selectedSheet, setSelectedSheet] = useState<{
    fileId: string;
    sheetId: string;
  } | null>(null);

  const filtered = useMemo(() => {
    if (!search.trim()) return files;
    const q = search.toLowerCase();
    return files.filter(
      (f) =>
        f.name.toLowerCase().includes(q) ||
        f.sheets.some((s) => s.name.toLowerCase().includes(q)),
    );
  }, [files, search]);

  const handleConfirm = () => {
    if (selectedSheet) {
      onSelectSheet(selectedSheet.fileId, selectedSheet.sheetId);
      onClose();
    }
  };

  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Select Spreadsheet" size="lg">
      <div className="flex flex-col gap-4" style={{ minHeight: '400px' }}>
        {/* Search */}
        <Input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search files and sheets..."
          leftIcon={<Search className="h-4 w-4" />}
        />

        {/* File list */}
        <div className="flex-1 overflow-y-auto space-y-2">
          {filtered.length === 0 ? (
            <EmptyState
              icon={<FileSpreadsheet className="h-8 w-8" />}
              title="No files found"
              description={
                search
                  ? 'Try a different search term.'
                  : 'Upload a spreadsheet file first.'
              }
            />
          ) : (
            filtered.map((file) => (
              <div
                key={file.id}
                className="rounded-lg border border-rdm-bg-light overflow-hidden"
              >
                {/* File header */}
                <button
                  className={cn(
                    'flex w-full items-center gap-3 px-4 py-3 text-left transition-colors',
                    expandedFile === file.id
                      ? 'bg-rdm-bg-light/50'
                      : 'hover:bg-rdm-bg-light/30',
                  )}
                  onClick={() =>
                    setExpandedFile(
                      expandedFile === file.id ? null : file.id,
                    )
                  }
                >
                  <FileSpreadsheet className="h-5 w-5 shrink-0 text-rdm-primary" />
                  <div className="flex-1 min-w-0">
                    <p className="truncate text-sm font-medium text-rdm-text-primary">
                      {file.name}
                    </p>
                    <div className="flex items-center gap-3 mt-0.5 text-xs text-rdm-text-muted">
                      <span>{formatFileSize(file.size)}</span>
                      <span className="flex items-center gap-1">
                        <Clock className="h-3 w-3" />
                        {formatDistanceToNow(new Date(file.uploadedAt), {
                          addSuffix: true,
                        })}
                      </span>
                      <Badge variant="neutral" size="sm">
                        {file.sheets.length} sheet
                        {file.sheets.length !== 1 ? 's' : ''}
                      </Badge>
                    </div>
                  </div>
                  <ChevronRight
                    className={cn(
                      'h-4 w-4 shrink-0 text-rdm-text-muted transition-transform',
                      expandedFile === file.id && 'rotate-90',
                    )}
                  />
                </button>

                {/* Sheets list */}
                {expandedFile === file.id && (
                  <div className="border-t border-rdm-bg-light bg-rdm-bg-dark/50">
                    {file.sheets.map((sheet) => {
                      const isSelected =
                        selectedSheet?.fileId === file.id &&
                        selectedSheet?.sheetId === sheet.id;

                      return (
                        <button
                          key={sheet.id}
                          className={cn(
                            'flex w-full items-center gap-3 px-6 py-2.5 text-left transition-colors',
                            isSelected
                              ? 'bg-rdm-primary/10 border-l-2 border-l-rdm-primary'
                              : 'hover:bg-rdm-bg-light/30 border-l-2 border-l-transparent',
                          )}
                          onClick={() =>
                            setSelectedSheet({
                              fileId: file.id,
                              sheetId: sheet.id,
                            })
                          }
                        >
                          <Table2
                            className={cn(
                              'h-4 w-4 shrink-0',
                              isSelected
                                ? 'text-rdm-primary'
                                : 'text-rdm-text-muted',
                            )}
                          />
                          <div className="flex-1 min-w-0">
                            <p
                              className={cn(
                                'text-sm',
                                isSelected
                                  ? 'font-semibold text-rdm-primary'
                                  : 'font-medium text-rdm-text-primary',
                              )}
                            >
                              {sheet.name}
                            </p>
                            <p className="text-xs text-rdm-text-muted">
                              {sheet.rowCount.toLocaleString()} rows,{' '}
                              {sheet.columnCount} columns
                            </p>
                          </div>
                          {isSelected && (
                            <CheckCircle2 className="h-4 w-4 shrink-0 text-rdm-primary" />
                          )}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            ))
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-rdm-bg-light pt-4">
          <div>
            {selectedSheet && (
              <p className="text-xs text-rdm-text-muted">
                Selected:{' '}
                <span className="font-medium text-rdm-text-primary">
                  {files.find((f) => f.id === selectedSheet.fileId)?.name} /{' '}
                  {files
                    .find((f) => f.id === selectedSheet.fileId)
                    ?.sheets.find((s) => s.id === selectedSheet.sheetId)?.name}
                </span>
              </p>
            )}
          </div>
          <div className="flex gap-3">
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button
              variant="primary"
              onClick={handleConfirm}
              disabled={!selectedSheet}
            >
              Select Sheet
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
