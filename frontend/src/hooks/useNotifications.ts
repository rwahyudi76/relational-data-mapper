'use client';

import { useCallback } from 'react';
import { useNotificationStore, type ToastType } from '@/stores/notificationStore';

/**
 * Convenience hook for toast notifications.
 */
export function useNotifications() {
  const { addToast, removeToast, clearToasts, notifications, unreadCount, markAsRead, markAllAsRead } =
    useNotificationStore();

  const toast = useCallback(
    (type: ToastType, title: string, message?: string, duration?: number) => {
      return addToast({ type, title, message, duration });
    },
    [addToast],
  );

  const success = useCallback(
    (title: string, message?: string) => toast('success', title, message),
    [toast],
  );

  const error = useCallback(
    (title: string, message?: string) => toast('error', title, message),
    [toast],
  );

  const warning = useCallback(
    (title: string, message?: string) => toast('warning', title, message),
    [toast],
  );

  const info = useCallback(
    (title: string, message?: string) => toast('info', title, message),
    [toast],
  );

  return {
    toast,
    success,
    error,
    warning,
    info,
    removeToast,
    clearToasts,
    notifications,
    unreadCount,
    markAsRead,
    markAllAsRead,
  };
}
