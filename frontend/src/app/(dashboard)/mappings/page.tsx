'use client';

import { GitBranch, Plus } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';

export default function MappingsPage() {
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-rdm-text-primary">Mappings</h1>
          <p className="mt-1 text-sm text-rdm-text-muted">
            Design and manage data mapping projects.
          </p>
        </div>
        <Button leftIcon={<Plus className="h-4 w-4" />}>
          Create Mapping
        </Button>
      </div>

      <EmptyState
        icon={<GitBranch className="h-8 w-8" />}
        title="No mappings yet"
        description="Create a mapping to define how data flows between sources."
        actionLabel="Create Mapping"
        onAction={() => {}}
      />
    </div>
  );
}
