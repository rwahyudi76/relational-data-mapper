'use client';

import { Play } from 'lucide-react';
import { EmptyState } from '@/components/ui/EmptyState';

export default function JobsPage() {
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-rdm-text-primary">Jobs</h1>
          <p className="mt-1 text-sm text-rdm-text-muted">
            Monitor data mapping job executions and results.
          </p>
        </div>
      </div>

      <EmptyState
        icon={<Play className="h-8 w-8" />}
        title="No jobs"
        description="Jobs will appear here when you run a mapping."
      />
    </div>
  );
}
