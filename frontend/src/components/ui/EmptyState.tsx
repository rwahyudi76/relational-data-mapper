'use client';

import type { ReactNode } from 'react';
import { cn } from '@/utils/cn';
import { Button } from './Button';

interface EmptyStateProps {
  icon?: ReactNode;
  title: string;
  description?: string;
  actionLabel?: string;
  onAction?: () => void;
  className?: string;
}

export function EmptyState({
  icon,
  title,
  description,
  actionLabel,
  onAction,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center py-16 px-4 text-center',
        className,
      )}
    >
      {icon && (
        <div className="mb-4 rounded-full bg-rdm-bg-light p-4 text-rdm-text-muted">
          {icon}
        </div>
      )}
      <h3 className="text-lg font-semibold text-rdm-text-primary">{title}</h3>
      {description && (
        <p className="mt-1 max-w-sm text-sm text-rdm-text-muted">
          {description}
        </p>
      )}
      {actionLabel && onAction && (
        <Button variant="primary" size="sm" className="mt-4" onClick={onAction}>
          {actionLabel}
        </Button>
      )}
    </div>
  );
}
