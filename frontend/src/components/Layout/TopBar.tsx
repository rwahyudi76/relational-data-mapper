'use client';

import { useState } from 'react';
import { Search, Bell, Sun, Moon } from 'lucide-react';
import { cn } from '@/utils/cn';
import { useNotificationStore } from '@/stores/notificationStore';
import { Breadcrumb } from './Breadcrumb';

export function TopBar() {
  const [isDark, setIsDark] = useState(true);
  const [searchOpen, setSearchOpen] = useState(false);
  const { unreadCount } = useNotificationStore();

  const toggleTheme = () => {
    setIsDark(!isDark);
    document.documentElement.classList.toggle('dark');
  };

  return (
    <header className="flex h-14 items-center justify-between border-b border-rdm-bg-light bg-rdm-bg-surface px-6">
      <Breadcrumb />

      <div className="flex items-center gap-2">
        {/* Search */}
        <div className="relative">
          {searchOpen ? (
            <input
              autoFocus
              type="text"
              placeholder="Search..."
              className="w-64 rounded-lg border border-rdm-bg-light bg-rdm-bg-dark px-3 py-1.5 text-sm text-rdm-text-primary placeholder:text-rdm-text-muted/60 focus:outline-none focus:ring-1 focus:ring-rdm-primary"
              onBlur={() => setSearchOpen(false)}
              onKeyDown={(e) => e.key === 'Escape' && setSearchOpen(false)}
            />
          ) : (
            <button
              onClick={() => setSearchOpen(true)}
              className="rounded-lg p-2 text-rdm-text-muted hover:bg-rdm-bg-light hover:text-rdm-text-primary transition-colors"
              title="Search (Ctrl+K)"
            >
              <Search className="h-5 w-5" />
            </button>
          )}
        </div>

        {/* Notifications */}
        <button
          className="relative rounded-lg p-2 text-rdm-text-muted hover:bg-rdm-bg-light hover:text-rdm-text-primary transition-colors"
          title="Notifications"
        >
          <Bell className="h-5 w-5" />
          {unreadCount > 0 && (
            <span
              className={cn(
                'absolute -right-0.5 -top-0.5 flex items-center justify-center rounded-full bg-rdm-error text-[10px] font-bold text-white',
                unreadCount > 9 ? 'h-5 w-5' : 'h-4 w-4',
              )}
            >
              {unreadCount > 99 ? '99+' : unreadCount}
            </span>
          )}
        </button>

        {/* Theme toggle */}
        <button
          onClick={toggleTheme}
          className="rounded-lg p-2 text-rdm-text-muted hover:bg-rdm-bg-light hover:text-rdm-text-primary transition-colors"
          title="Toggle theme"
        >
          {isDark ? <Sun className="h-5 w-5" /> : <Moon className="h-5 w-5" />}
        </button>
      </div>
    </header>
  );
}
