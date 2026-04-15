'use client';

import { Database, Plus } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';

export default function SourcesPage() {
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-rdm-text-primary">
            Data Sources
          </h1>
          <p className="mt-1 text-sm text-rdm-text-muted">
            Manage your database connections and data sources.
          </p>
        </div>
        <Button leftIcon={<Plus className="h-4 w-4" />}>Add Source</Button>
      </div>

      <EmptyState
        icon={<Database className="h-8 w-8" />}
        title="No data sources"
        description="Connect your first database or data source to get started."
        actionLabel="Add Source"
        onAction={() => {}}
      />
    </div>
  );
}
