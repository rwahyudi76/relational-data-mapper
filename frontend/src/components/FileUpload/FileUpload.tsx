'use client';

import { useState, useRef, useCallback } from 'react';
import { cn } from '@/utils/cn';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import {
  Upload,
  File,
  FileSpreadsheet,
  FileJson,
  X,
  CheckCircle2,
  AlertCircle,
  Loader2,
} from 'lucide-react';

interface UploadedFile {
  id: string;
  file: File;
  progress: number;
  status: 'pending' | 'uploading' | 'complete' | 'error';
  error?: string;
}

interface FileUploadProps {
  accept?: string;
  maxSize?: number; // in MB
  maxFiles?: number;
  onUpload: (files: File[]) => Promise<void>;
  className?: string;
}

const ACCEPTED_TYPES: Record<string, { icon: typeof File; label: string }> = {
  'text/csv': { icon: FileSpreadsheet, label: 'CSV' },
  'application/vnd.ms-excel': { icon: FileSpreadsheet, label: 'XLS' },
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': {
    icon: FileSpreadsheet,
    label: 'XLSX',
  },
  'application/json': { icon: FileJson, label: 'JSON' },
};

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function getFileIcon(type: string) {
  const config = ACCEPTED_TYPES[type];
  if (config) {
    const Icon = config.icon;
    return <Icon className="h-5 w-5 text-rdm-primary" />;
  }
  return <File className="h-5 w-5 text-rdm-text-muted" />;
}

export function FileUpload({
  accept = '.csv,.xls,.xlsx,.json',
  maxSize = 50,
  maxFiles = 5,
  onUpload,
  className,
}: FileUploadProps) {
  const [files, setFiles] = useState<UploadedFile[]>([]);
  const [isDragOver, setIsDragOver] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const validateFile = useCallback(
    (file: File): string | null => {
      if (file.size > maxSize * 1024 * 1024) {
        return `File exceeds ${maxSize}MB limit`;
      }
      return null;
    },
    [maxSize],
  );

  const addFiles = useCallback(
    (newFiles: FileList | File[]) => {
      const fileArray = Array.from(newFiles).slice(
        0,
        maxFiles - files.length,
      );

      const uploadFiles: UploadedFile[] = fileArray.map((file) => {
        const error = validateFile(file);
        return {
          id: `${file.name}-${Date.now()}-${Math.random().toString(36).slice(2)}`,
          file,
          progress: 0,
          status: error ? 'error' : 'pending',
          error: error || undefined,
        };
      });

      setFiles((prev) => [...prev, ...uploadFiles]);
    },
    [files.length, maxFiles, validateFile],
  );

  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      setIsDragOver(false);
      if (e.dataTransfer.files.length > 0) {
        addFiles(e.dataTransfer.files);
      }
    },
    [addFiles],
  );

  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(true);
  }, []);

  const handleDragLeave = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(false);
  }, []);

  const handleInputChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      if (e.target.files && e.target.files.length > 0) {
        addFiles(e.target.files);
        e.target.value = '';
      }
    },
    [addFiles],
  );

  const removeFile = useCallback((id: string) => {
    setFiles((prev) => prev.filter((f) => f.id !== id));
  }, []);

  const handleUpload = useCallback(async () => {
    const pendingFiles = files.filter((f) => f.status === 'pending');
    if (pendingFiles.length === 0) return;

    setIsUploading(true);

    // Simulate progress updates
    const fileIds = pendingFiles.map((f) => f.id);
    setFiles((prev) =>
      prev.map((f) =>
        fileIds.includes(f.id) ? { ...f, status: 'uploading' as const, progress: 0 } : f,
      ),
    );

    // Progress simulation
    const interval = setInterval(() => {
      setFiles((prev) =>
        prev.map((f) =>
          f.status === 'uploading' && f.progress < 90
            ? { ...f, progress: f.progress + Math.random() * 15 }
            : f,
        ),
      );
    }, 200);

    try {
      await onUpload(pendingFiles.map((f) => f.file));
      clearInterval(interval);
      setFiles((prev) =>
        prev.map((f) =>
          fileIds.includes(f.id)
            ? { ...f, status: 'complete' as const, progress: 100 }
            : f,
        ),
      );
    } catch (error) {
      clearInterval(interval);
      const errorMessage =
        error instanceof Error ? error.message : 'Upload failed';
      setFiles((prev) =>
        prev.map((f) =>
          fileIds.includes(f.id)
            ? { ...f, status: 'error' as const, error: errorMessage }
            : f,
        ),
      );
    } finally {
      setIsUploading(false);
    }
  }, [files, onUpload]);

  return (
    <div className={cn('space-y-4', className)}>
      {/* Drop zone */}
      <div
        onDrop={handleDrop}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onClick={() => inputRef.current?.click()}
        className={cn(
          'relative flex flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed px-6 py-12 cursor-pointer transition-all',
          isDragOver
            ? 'border-rdm-primary bg-rdm-primary/10 scale-[1.01]'
            : 'border-rdm-bg-light bg-rdm-bg-dark hover:border-rdm-primary/50 hover:bg-rdm-bg-light/30',
          files.length >= maxFiles && 'opacity-50 pointer-events-none',
        )}
      >
        <div
          className={cn(
            'rounded-full p-3 transition-colors',
            isDragOver ? 'bg-rdm-primary/20' : 'bg-rdm-bg-light',
          )}
        >
          <Upload
            className={cn(
              'h-6 w-6 transition-colors',
              isDragOver ? 'text-rdm-primary' : 'text-rdm-text-muted',
            )}
          />
        </div>
        <div className="text-center">
          <p className="text-sm font-medium text-rdm-text-primary">
            {isDragOver
              ? 'Drop files here'
              : 'Drag and drop files, or click to browse'}
          </p>
          <p className="mt-1 text-xs text-rdm-text-muted">
            Supports CSV, XLS, XLSX, JSON up to {maxSize}MB
          </p>
        </div>
        <input
          ref={inputRef}
          type="file"
          accept={accept}
          multiple={maxFiles > 1}
          onChange={handleInputChange}
          className="sr-only"
        />
      </div>

      {/* File list */}
      {files.length > 0 && (
        <div className="space-y-2">
          {files.map((uploadFile) => (
            <div
              key={uploadFile.id}
              className={cn(
                'flex items-center gap-3 rounded-lg border px-4 py-3 transition-all',
                uploadFile.status === 'error'
                  ? 'border-rdm-error/30 bg-rdm-error/5'
                  : uploadFile.status === 'complete'
                    ? 'border-rdm-success/30 bg-rdm-success/5'
                    : 'border-rdm-bg-light bg-rdm-bg-surface',
              )}
            >
              {getFileIcon(uploadFile.file.type)}

              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2">
                  <p className="truncate text-sm font-medium text-rdm-text-primary">
                    {uploadFile.file.name}
                  </p>
                  <span className="text-xs text-rdm-text-muted">
                    {formatFileSize(uploadFile.file.size)}
                  </span>
                </div>

                {uploadFile.status === 'uploading' && (
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-rdm-bg-light">
                    <div
                      className="h-full rounded-full bg-rdm-primary transition-all duration-300"
                      style={{ width: `${Math.min(uploadFile.progress, 100)}%` }}
                    />
                  </div>
                )}

                {uploadFile.error && (
                  <p className="mt-0.5 text-xs text-rdm-error">
                    {uploadFile.error}
                  </p>
                )}
              </div>

              {/* Status icon */}
              <div className="shrink-0">
                {uploadFile.status === 'uploading' && (
                  <Loader2 className="h-4 w-4 animate-spin text-rdm-primary" />
                )}
                {uploadFile.status === 'complete' && (
                  <CheckCircle2 className="h-4 w-4 text-rdm-success" />
                )}
                {uploadFile.status === 'error' && (
                  <AlertCircle className="h-4 w-4 text-rdm-error" />
                )}
              </div>

              <button
                onClick={(e) => {
                  e.stopPropagation();
                  removeFile(uploadFile.id);
                }}
                className="rounded p-1 text-rdm-text-muted hover:bg-rdm-bg-light hover:text-rdm-text-primary transition-colors"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}

          {/* Upload button */}
          {files.some((f) => f.status === 'pending') && (
            <Button
              variant="primary"
              onClick={handleUpload}
              isLoading={isUploading}
              leftIcon={<Upload className="h-4 w-4" />}
              className="w-full"
            >
              Upload {files.filter((f) => f.status === 'pending').length} file
              {files.filter((f) => f.status === 'pending').length !== 1 ? 's' : ''}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
