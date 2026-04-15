'use client';

import { useState, useRef, useEffect } from 'react';
import { ChevronsUpDown, Plus, Check } from 'lucide-react';
import { cn } from '@/utils/cn';
import { useWorkspaceStore } from '@/stores/workspaceStore';

interface WorkspaceSwitcherProps {
  collapsed?: boolean;
}

export function WorkspaceSwitcher({ collapsed = false }: WorkspaceSwitcherProps) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const { workspaces, currentWorkspace, setCurrentWorkspace, fetchWorkspaces } =
    useWorkspaceStore();

  useEffect(() => {
    void fetchWorkspaces();
  }, [fetchWorkspaces]);

  // Close dropdown on outside click
  useEffect(() => {
    const handleClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClick);
    return () => document.removeEventListener('mousedown', handleClick);
  }, []);

  if (collapsed) {
    return (
      <button
        onClick={() => setOpen(!open)}
        className="flex h-9 w-9 items-center justify-center rounded-lg bg-rdm-primary/20 text-sm font-bold text-rdm-primary"
        title={currentWorkspace?.name || 'Select workspace'}
      >
        {currentWorkspace?.name?.charAt(0).toUpperCase() || 'W'}
      </button>
    );
  }

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen(!open)}
        className={cn(
          'flex w-full items-center gap-2 rounded-lg border border-rdm-bg-light px-3 py-2 text-left transition-colors',
          'hover:bg-rdm-bg-light',
          open && 'bg-rdm-bg-light',
        )}
      >
        <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded bg-rdm-primary/20 text-xs font-bold text-rdm-primary">
          {currentWorkspace?.name?.charAt(0).toUpperCase() || 'W'}
        </div>
        <span className="flex-1 truncate text-sm text-rdm-text-primary">
          {currentWorkspace?.name || 'Select workspace'}
        </span>
        <ChevronsUpDown className="h-4 w-4 text-rdm-text-muted" />
      </button>

      {open && (
        <div className="absolute left-0 right-0 top-full z-50 mt-1 rounded-lg border border-rdm-bg-light bg-rdm-bg-surface py-1 shadow-xl">
          {workspaces.map((ws) => (
            <button
              key={ws.id}
              onClick={() => {
                setCurrentWorkspace(ws);
                setOpen(false);
              }}
              className="flex w-full items-center gap-2 px-3 py-2 text-sm text-rdm-text-primary hover:bg-rdm-bg-light"
            >
              <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded bg-rdm-secondary/20 text-xs font-bold text-rdm-secondary">
                {ws.name.charAt(0).toUpperCase()}
              </div>
              <span className="flex-1 truncate">{ws.name}</span>
              {currentWorkspace?.id === ws.id && (
                <Check className="h-4 w-4 text-rdm-primary" />
              )}
            </button>
          ))}
          <div className="border-t border-rdm-bg-light mt-1 pt-1">
            <button className="flex w-full items-center gap-2 px-3 py-2 text-sm text-rdm-text-muted hover:bg-rdm-bg-light hover:text-rdm-text-primary">
              <Plus className="h-4 w-4" />
              <span>Create workspace</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
