'use client';

import type { HTMLAttributes } from 'react';
import { cn } from '@/utils/cn';

type BadgeVariant = 'info' | 'success' | 'warning' | 'error' | 'neutral';

interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  variant?: BadgeVariant;
  size?: 'sm' | 'md';
  dot?: boolean;
}

const variantStyles: Record<BadgeVariant, string> = {
  info: 'bg-rdm-primary/15 text-rdm-primary border-rdm-primary/30',
  success: 'bg-rdm-success/15 text-rdm-success border-rdm-success/30',
  warning: 'bg-rdm-warning/15 text-rdm-warning border-rdm-warning/30',
  error: 'bg-rdm-error/15 text-rdm-error border-rdm-error/30',
  neutral: 'bg-rdm-bg-light/50 text-rdm-text-muted border-rdm-bg-light',
};

const dotColors: Record<BadgeVariant, string> = {
  info: 'bg-rdm-primary',
  success: 'bg-rdm-success',
  warning: 'bg-rdm-warning',
  error: 'bg-rdm-error',
  neutral: 'bg-rdm-text-muted',
};

export function Badge({
  variant = 'neutral',
  size = 'sm',
  dot = false,
  className,
  children,
  ...props
}: BadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border font-medium',
        size === 'sm' ? 'px-2 py-0.5 text-xs' : 'px-3 py-1 text-sm',
        variantStyles[variant],
        className,
      )}
      {...props}
    >
      {dot && (
        <span className={cn('h-1.5 w-1.5 rounded-full', dotColors[variant])} />
      )}
      {children}
    </span>
  );
}
