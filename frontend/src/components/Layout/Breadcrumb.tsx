'use client';

import { useMemo } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ChevronRight, Home } from 'lucide-react';

interface BreadcrumbSegment {
  label: string;
  href: string;
}

const LABEL_MAP: Record<string, string> = {
  dashboard: 'Dashboard',
  sources: 'Sources',
  mappings: 'Mappings',
  jobs: 'Jobs',
  settings: 'Settings',
};

export function Breadcrumb() {
  const pathname = usePathname();

  const segments: BreadcrumbSegment[] = useMemo(() => {
    const parts = pathname.split('/').filter(Boolean);
    return parts.map((part, index) => ({
      label: LABEL_MAP[part] || part.charAt(0).toUpperCase() + part.slice(1),
      href: '/' + parts.slice(0, index + 1).join('/'),
    }));
  }, [pathname]);

  return (
    <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-sm">
      <Link
        href="/dashboard"
        className="text-rdm-text-muted hover:text-rdm-text-primary transition-colors"
      >
        <Home className="h-4 w-4" />
      </Link>
      {segments.map((segment, index) => {
        const isLast = index === segments.length - 1;
        return (
          <span key={segment.href} className="flex items-center gap-1.5">
            <ChevronRight className="h-3.5 w-3.5 text-rdm-text-muted/50" />
            {isLast ? (
              <span className="font-medium text-rdm-text-primary">
                {segment.label}
              </span>
            ) : (
              <Link
                href={segment.href}
                className="text-rdm-text-muted hover:text-rdm-text-primary transition-colors"
              >
                {segment.label}
              </Link>
            )}
          </span>
        );
      })}
    </nav>
  );
}
