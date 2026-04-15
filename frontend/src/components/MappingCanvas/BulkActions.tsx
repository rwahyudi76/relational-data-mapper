'use client';

import { useState } from 'react';
import type { Edge } from 'reactflow';
import { cn } from '@/utils/cn';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import type { TransformType } from '@/types/mapping';
import {
  Trash2,
  Wand2,
  ChevronDown,
  CheckCircle2,
  Layers,
} from 'lucide-react';

interface BulkActionsProps {
  selectedEdges: Edge[];
  onBulkTransform: (transform: TransformType) => void;
  onBulkDelete: () => void;
}

const transforms: { value: TransformType; label: string }[] = [
  { value: 'direct', label: 'Direct Copy' },
  { value: 'concatenate', label: 'Concatenate' },
  { value: 'split', label: 'Split' },
  { value: 'lookup', label: 'Lookup' },
  { value: 'calculate', label: 'Calculate' },
  { value: 'format', label: 'Format' },
  { value: 'conditional', label: 'Conditional' },
  { value: 'aggregate', label: 'Aggregate' },
  { value: 'custom_sql', label: 'Custom SQL' },
];

export function BulkActions({
  selectedEdges,
  onBulkTransform,
  onBulkDelete,
}: BulkActionsProps) {
  const [showTransforms, setShowTransforms] = useState(false);

  if (selectedEdges.length === 0) return null;

  return (
    <div
      className={cn(
        'flex items-center gap-3 rounded-xl border border-rdm-bg-light',
        'bg-rdm-bg-surface/95 px-4 py-2 shadow-2xl backdrop-blur-sm',
        'animate-fade-in',
      )}
    >
      <div className="flex items-center gap-2">
        <Layers className="h-4 w-4 text-rdm-primary" />
        <Badge variant="info" size="sm">
          {selectedEdges.length} selected
        </Badge>
      </div>

      <div className="h-5 w-px bg-rdm-bg-light" />

      {/* Bulk transform dropdown */}
      <div className="relative">
        <Button
          variant="outline"
          size="sm"
          onClick={() => setShowTransforms(!showTransforms)}
          leftIcon={<Wand2 className="h-3.5 w-3.5" />}
          rightIcon={<ChevronDown className="h-3 w-3" />}
        >
          Transform
        </Button>

        {showTransforms && (
          <div className="absolute bottom-full left-0 mb-2 w-48 rounded-lg border border-rdm-bg-light bg-rdm-bg-surface shadow-xl">
            <div className="max-h-60 overflow-y-auto py-1">
              {transforms.map((t) => (
                <button
                  key={t.value}
                  className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm text-rdm-text-primary hover:bg-rdm-bg-light transition-colors"
                  onClick={() => {
                    onBulkTransform(t.value);
                    setShowTransforms(false);
                  }}
                >
                  <CheckCircle2 className="h-3.5 w-3.5 text-rdm-text-muted" />
                  {t.label}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

      <Button
        variant="danger"
        size="sm"
        onClick={onBulkDelete}
        leftIcon={<Trash2 className="h-3.5 w-3.5" />}
      >
        Delete
      </Button>
    </div>
  );
}
