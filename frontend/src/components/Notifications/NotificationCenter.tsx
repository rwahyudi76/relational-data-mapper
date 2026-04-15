'use client';

import { useState, useRef, useEffect } from 'react';
import { Bell, Check, Trash2, ExternalLink } from 'lucide-react';
import { cn } from '@/utils/cn';
import { useNotificationStore, type Notification } from '@/stores/notificationStore';
import { formatDistanceToNow } from 'date-fns';

function NotificationItem({ notification }: { notification: Notification }) {
  const markAsRead = useNotificationStore((s) => s.markAsRead);

  return (
    <div
      className={cn(
        'flex gap-3 px-4 py-3 hover:bg-rdm-bg-light/50 transition-colors cursor-pointer',
        !notification.read && 'bg-rdm-primary/5',
      )}
      onClick={() => markAsRead(notification.id)}
    >
      <div className="mt-1 shrink-0">
        {!notification.read && (
          <span className="block h-2 w-2 rounded-full bg-rdm-primary" />
        )}
        {notification.read && <span className="block h-2 w-2" />}
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-sm font-medium text-rdm-text-primary">
          {notification.title}
        </p>
        <p className="mt-0.5 text-xs text-rdm-text-muted line-clamp-2">
          {notification.message}
        </p>
        <p className="mt-1 text-xs text-rdm-text-muted/60">
          {formatDistanceToNow(new Date(notification.createdAt), {
            addSuffix: true,
          })}
        </p>
      </div>
      {notification.actionUrl && (
        <ExternalLink className="mt-1 h-4 w-4 shrink-0 text-rdm-text-muted" />
      )}
    </div>
  );
}

export function NotificationCenter() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const { notifications, unreadCount, markAllAsRead, clearNotifications } =
    useNotificationStore();

  useEffect(() => {
    const handleClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClick);
    return () => document.removeEventListener('mousedown', handleClick);
  }, []);

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen(!open)}
        className="relative rounded-lg p-2 text-rdm-text-muted hover:bg-rdm-bg-light hover:text-rdm-text-primary transition-colors"
      >
        <Bell className="h-5 w-5" />
        {unreadCount > 0 && (
          <span className="absolute -right-0.5 -top-0.5 flex h-4 w-4 items-center justify-center rounded-full bg-rdm-error text-[10px] font-bold text-white">
            {unreadCount > 9 ? '9+' : unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 top-full z-50 mt-2 w-96 rounded-xl border border-rdm-bg-light bg-rdm-bg-surface shadow-xl">
          <div className="flex items-center justify-between border-b border-rdm-bg-light px-4 py-3">
            <h3 className="text-sm font-semibold text-rdm-text-primary">
              Notifications
            </h3>
            <div className="flex gap-1">
              {unreadCount > 0 && (
                <button
                  onClick={markAllAsRead}
                  className="rounded p-1 text-rdm-text-muted hover:text-rdm-text-primary transition-colors"
                  title="Mark all as read"
                >
                  <Check className="h-4 w-4" />
                </button>
              )}
              {notifications.length > 0 && (
                <button
                  onClick={clearNotifications}
                  className="rounded p-1 text-rdm-text-muted hover:text-rdm-error transition-colors"
                  title="Clear all"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              )}
            </div>
          </div>

          <div className="max-h-96 overflow-y-auto">
            {notifications.length === 0 ? (
              <div className="py-8 text-center text-sm text-rdm-text-muted">
                No notifications
              </div>
            ) : (
              <div className="divide-y divide-rdm-bg-light/50">
                {notifications.map((n) => (
                  <NotificationItem key={n.id} notification={n} />
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
