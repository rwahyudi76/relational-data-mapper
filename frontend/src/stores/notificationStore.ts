import { create } from 'zustand';

export type ToastType = 'success' | 'error' | 'warning' | 'info';

export interface Toast {
  id: string;
  type: ToastType;
  title: string;
  message?: string;
  duration?: number;
  createdAt: number;
}

export interface Notification {
  id: string;
  type: 'job_complete' | 'job_failed' | 'invite' | 'system';
  title: string;
  message: string;
  read: boolean;
  createdAt: string;
  actionUrl?: string;
}

interface NotificationState {
  toasts: Toast[];
  notifications: Notification[];
  unreadCount: number;

  addToast: (toast: Omit<Toast, 'id' | 'createdAt'>) => string;
  removeToast: (id: string) => void;
  clearToasts: () => void;

  addNotification: (notification: Omit<Notification, 'id'>) => void;
  markAsRead: (id: string) => void;
  markAllAsRead: () => void;
  clearNotifications: () => void;
}

const MAX_TOASTS = 5;

let toastCounter = 0;
let notifCounter = 0;

export const useNotificationStore = create<NotificationState>()((set) => ({
  toasts: [],
  notifications: [],
  unreadCount: 0,

  addToast: (toast) => {
    const id = `toast-${++toastCounter}`;
    set((state) => {
      const newToasts = [
        ...state.toasts,
        { ...toast, id, createdAt: Date.now() },
      ];
      // Keep only the latest MAX_TOASTS
      return { toasts: newToasts.slice(-MAX_TOASTS) };
    });
    return id;
  },

  removeToast: (id: string) =>
    set((state) => ({
      toasts: state.toasts.filter((t) => t.id !== id),
    })),

  clearToasts: () => set({ toasts: [] }),

  addNotification: (notification) => {
    const id = `notif-${++notifCounter}`;
    set((state) => ({
      notifications: [{ ...notification, id }, ...state.notifications],
      unreadCount: state.unreadCount + (notification.read ? 0 : 1),
    }));
  },

  markAsRead: (id: string) =>
    set((state) => {
      const found = state.notifications.find((n) => n.id === id && !n.read);
      return {
        notifications: state.notifications.map((n) =>
          n.id === id ? { ...n, read: true } : n,
        ),
        unreadCount: found ? state.unreadCount - 1 : state.unreadCount,
      };
    }),

  markAllAsRead: () =>
    set((state) => ({
      notifications: state.notifications.map((n) => ({ ...n, read: true })),
      unreadCount: 0,
    })),

  clearNotifications: () => set({ notifications: [], unreadCount: 0 }),
}));
