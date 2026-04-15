'use client';

import { useEffect } from 'react';
import { X, CheckCircle, AlertCircle, AlertTriangle, Info } from 'lucide-react';
import { cn } from '@/utils/cn';
import {
  useNotificationStore,
  type Toast,
  type ToastType,
} from '@/stores/notificationStore';

const DEFAULT_DURATION = 5000;

const toastConfig: Record<
  ToastType,
  { icon: typeof CheckCircle; color: string; bg: string; border: string }
> = {
  success: {
    icon: CheckCircle,
    color: 'text-rdm-success',
    bg: 'bg-rdm-success/10',
    border: 'border-rdm-success/30',
  },
  error: {
    icon: AlertCircle,
    color: 'text-rdm-error',
    bg: 'bg-rdm-error/10',
    border: 'border-rdm-error/30',
  },
  warning: {
    icon: AlertTriangle,
    color: 'text-rdm-warning',
    bg: 'bg-rdm-warning/10',
    border: 'border-rdm-warning/30',
  },
  info: {
    icon: Info,
    color: 'text-rdm-primary',
    bg: 'bg-rdm-primary/10',
    border: 'border-rdm-primary/30',
  },
};

function ToastItem({ toast }: { toast: Toast }) {
  const removeToast = useNotificationStore((s) => s.removeToast);
  const config = toastConfig[toast.type];
  const Icon = config.icon;

  useEffect(() => {
    const duration = toast.duration || DEFAULT_DURATION;
    const timer = setTimeout(() => removeToast(toast.id), duration);
    return () => clearTimeout(timer);
  }, [toast.id, toast.duration, removeToast]);

  return (
    <div
      className={cn(
        'pointer-events-auto flex w-80 items-start gap-3 rounded-lg border p-4 shadow-lg animate-slide-in-right',
        'bg-rdm-bg-surface',
        config.border,
      )}
      role="alert"
    >
      <div className={cn('mt-0.5 shrink-0', config.color)}>
        <Icon className="h-5 w-5" />
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-sm font-medium text-rdm-text-primary">{toast.title}</p>
        {toast.message && (
          <p className="mt-0.5 text-xs text-rdm-text-muted">{toast.message}</p>
        )}
      </div>
      <button
        onClick={() => removeToast(toast.id)}
        className="shrink-0 rounded p-0.5 text-rdm-text-muted hover:text-rdm-text-primary transition-colors"
      >
        <X className="h-4 w-4" />
      </button>
    </div>
  );
}

export function ToastProvider() {
  const toasts = useNotificationStore((s) => s.toasts);

  if (toasts.length === 0) return null;

  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-[100] flex flex-col gap-2">
      {toasts.map((toast) => (
        <ToastItem key={toast.id} toast={toast} />
      ))}
    </div>
  );
}
