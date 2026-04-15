'use client';

import { useState, useEffect } from 'react';
import { cn } from '@/utils/cn';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Badge } from '@/components/ui/Badge';
import { Card, CardHeader, CardBody, CardFooter } from '@/components/ui/Card';
import type { TransformType, CanvasEdge } from '@/types/mapping';
import { useMappingStore } from '@/stores/mappingStore';
import {
  X,
  ArrowRight,
  Settings2,
  Code2,
  ShieldCheck,
  AlertCircle,
} from 'lucide-react';

interface MappingConfigPanelProps {
  edgeId: string | null;
  onClose: () => void;
  className?: string;
}

type NullHandling = 'skip' | 'default' | 'error' | 'empty_string' | 'zero';

interface ConfigState {
  transform: TransformType;
  expression: string;
  defaultValue: string;
  nullHandling: NullHandling;
  validateNotNull: boolean;
  validateType: boolean;
  validateLength: boolean;
  maxLength: number;
  description: string;
}

const transforms: { value: TransformType; label: string; description: string }[] = [
  { value: 'direct', label: 'Direct Copy', description: 'Copy value as-is' },
  { value: 'concatenate', label: 'Concatenate', description: 'Combine multiple fields' },
  { value: 'split', label: 'Split', description: 'Split a field into parts' },
  { value: 'lookup', label: 'Lookup', description: 'Map values via lookup table' },
  { value: 'calculate', label: 'Calculate', description: 'Apply math expression' },
  { value: 'format', label: 'Format', description: 'Format string or date' },
  { value: 'conditional', label: 'Conditional', description: 'If/else logic' },
  { value: 'aggregate', label: 'Aggregate', description: 'Group and aggregate' },
  { value: 'custom_sql', label: 'Custom SQL', description: 'Write custom SQL' },
];

const nullOptions: { value: NullHandling; label: string }[] = [
  { value: 'skip', label: 'Skip Row' },
  { value: 'default', label: 'Use Default Value' },
  { value: 'error', label: 'Raise Error' },
  { value: 'empty_string', label: 'Empty String' },
  { value: 'zero', label: 'Zero / False' },
];

export function MappingConfigPanel({
  edgeId,
  onClose,
  className,
}: MappingConfigPanelProps) {
  const { edges, setEdges } = useMappingStore();
  const edge = edges.find((e) => e.id === edgeId);

  const [config, setConfig] = useState<ConfigState>({
    transform: 'direct',
    expression: '',
    defaultValue: '',
    nullHandling: 'skip',
    validateNotNull: false,
    validateType: true,
    validateLength: false,
    maxLength: 255,
    description: '',
  });

  useEffect(() => {
    if (edge) {
      setConfig({
        transform: edge.data?.transform || 'direct',
        expression: edge.data?.expression || '',
        defaultValue: (edge.data as Record<string, unknown>)?.defaultValue as string || '',
        nullHandling: ((edge.data as Record<string, unknown>)?.nullHandling as NullHandling) || 'skip',
        validateNotNull: false,
        validateType: true,
        validateLength: false,
        maxLength: 255,
        description: '',
      });
    }
  }, [edge]);

  const handleSave = () => {
    if (!edgeId) return;

    const updatedEdges = edges.map((e) =>
      e.id === edgeId
        ? {
            ...e,
            data: {
              ...e.data,
              transform: config.transform,
              expression: config.expression || undefined,
            },
          }
        : e,
    );
    setEdges(updatedEdges);
    onClose();
  };

  if (!edgeId || !edge) return null;

  const sourceLabel = edge.source_handle?.replace('source-', '') || 'Source';
  const targetLabel = edge.target_handle?.replace('target-', '') || 'Target';

  return (
    <div
      className={cn(
        'fixed right-0 top-0 z-40 flex h-full w-[400px] flex-col',
        'border-l border-rdm-bg-light bg-rdm-bg-surface shadow-2xl',
        'animate-slide-in-right',
        className,
      )}
    >
      {/* Header */}
      <div className="flex items-center justify-between border-b border-rdm-bg-light px-4 py-3">
        <div className="flex items-center gap-2">
          <Settings2 className="h-5 w-5 text-rdm-primary" />
          <h2 className="text-base font-semibold text-rdm-text-primary">
            Mapping Config
          </h2>
        </div>
        <button
          onClick={onClose}
          className="rounded-lg p-1.5 text-rdm-text-muted hover:bg-rdm-bg-light hover:text-rdm-text-primary transition-colors"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Mapping path */}
      <div className="border-b border-rdm-bg-light px-4 py-3">
        <div className="flex items-center gap-2 text-sm">
          <Badge variant="info" size="sm">{sourceLabel}</Badge>
          <ArrowRight className="h-3.5 w-3.5 text-rdm-text-muted" />
          <Badge variant="neutral" size="sm">{targetLabel}</Badge>
        </div>
      </div>

      {/* Scrollable config body */}
      <div className="flex-1 overflow-y-auto space-y-4 p-4">
        {/* Transformation Rule */}
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <Code2 className="h-4 w-4 text-rdm-secondary" />
              <h3 className="text-sm font-semibold text-rdm-text-primary">
                Transformation
              </h3>
            </div>
          </CardHeader>
          <CardBody className="space-y-3">
            <div className="grid grid-cols-3 gap-2">
              {transforms.map((t) => (
                <button
                  key={t.value}
                  className={cn(
                    'rounded-lg border px-2 py-1.5 text-xs font-medium transition-colors',
                    config.transform === t.value
                      ? 'border-rdm-primary bg-rdm-primary/10 text-rdm-primary'
                      : 'border-rdm-bg-light text-rdm-text-muted hover:border-rdm-primary/50 hover:text-rdm-text-primary',
                  )}
                  onClick={() => setConfig((s) => ({ ...s, transform: t.value }))}
                  title={t.description}
                >
                  {t.label}
                </button>
              ))}
            </div>

            {config.transform !== 'direct' && (
              <div>
                <label className="mb-1.5 block text-xs font-medium text-rdm-text-primary">
                  Expression
                </label>
                <textarea
                  value={config.expression}
                  onChange={(e) =>
                    setConfig((s) => ({ ...s, expression: e.target.value }))
                  }
                  placeholder={
                    config.transform === 'custom_sql'
                      ? 'SELECT ... FROM ...'
                      : 'Enter expression...'
                  }
                  rows={3}
                  className={cn(
                    'w-full rounded-lg border border-rdm-bg-light bg-rdm-bg-dark px-3 py-2 text-sm text-rdm-text-primary',
                    'font-mono placeholder:text-rdm-text-muted/60',
                    'focus:border-rdm-primary focus:outline-none focus:ring-2 focus:ring-rdm-primary/50',
                  )}
                />
              </div>
            )}

            <Input
              label="Description (optional)"
              value={config.description}
              onChange={(e) =>
                setConfig((s) => ({ ...s, description: e.target.value }))
              }
              placeholder="What this mapping does..."
            />
          </CardBody>
        </Card>

        {/* Null Handling */}
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 text-rdm-warning" />
              <h3 className="text-sm font-semibold text-rdm-text-primary">
                Null Handling
              </h3>
            </div>
          </CardHeader>
          <CardBody className="space-y-3">
            <div className="space-y-2">
              {nullOptions.map((opt) => (
                <label
                  key={opt.value}
                  className={cn(
                    'flex items-center gap-2 rounded-lg border px-3 py-2 cursor-pointer transition-colors',
                    config.nullHandling === opt.value
                      ? 'border-rdm-primary bg-rdm-primary/5'
                      : 'border-rdm-bg-light hover:border-rdm-primary/50',
                  )}
                >
                  <input
                    type="radio"
                    name="nullHandling"
                    value={opt.value}
                    checked={config.nullHandling === opt.value}
                    onChange={() =>
                      setConfig((s) => ({ ...s, nullHandling: opt.value }))
                    }
                    className="sr-only"
                  />
                  <div
                    className={cn(
                      'h-3.5 w-3.5 rounded-full border-2 transition-colors',
                      config.nullHandling === opt.value
                        ? 'border-rdm-primary bg-rdm-primary'
                        : 'border-rdm-bg-light',
                    )}
                  >
                    {config.nullHandling === opt.value && (
                      <div className="h-full w-full rounded-full border-2 border-rdm-bg-surface" />
                    )}
                  </div>
                  <span className="text-sm text-rdm-text-primary">
                    {opt.label}
                  </span>
                </label>
              ))}
            </div>

            {config.nullHandling === 'default' && (
              <Input
                label="Default Value"
                value={config.defaultValue}
                onChange={(e) =>
                  setConfig((s) => ({ ...s, defaultValue: e.target.value }))
                }
                placeholder="Enter default value..."
              />
            )}
          </CardBody>
        </Card>

        {/* Validation */}
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-rdm-success" />
              <h3 className="text-sm font-semibold text-rdm-text-primary">
                Validation Rules
              </h3>
            </div>
          </CardHeader>
          <CardBody className="space-y-3">
            <label className="flex items-center gap-3 cursor-pointer">
              <input
                type="checkbox"
                checked={config.validateNotNull}
                onChange={(e) =>
                  setConfig((s) => ({ ...s, validateNotNull: e.target.checked }))
                }
                className="h-4 w-4 rounded border-rdm-bg-light bg-rdm-bg-dark text-rdm-primary focus:ring-rdm-primary"
              />
              <span className="text-sm text-rdm-text-primary">
                Require non-null value
              </span>
            </label>

            <label className="flex items-center gap-3 cursor-pointer">
              <input
                type="checkbox"
                checked={config.validateType}
                onChange={(e) =>
                  setConfig((s) => ({ ...s, validateType: e.target.checked }))
                }
                className="h-4 w-4 rounded border-rdm-bg-light bg-rdm-bg-dark text-rdm-primary focus:ring-rdm-primary"
              />
              <span className="text-sm text-rdm-text-primary">
                Validate type compatibility
              </span>
            </label>

            <label className="flex items-center gap-3 cursor-pointer">
              <input
                type="checkbox"
                checked={config.validateLength}
                onChange={(e) =>
                  setConfig((s) => ({ ...s, validateLength: e.target.checked }))
                }
                className="h-4 w-4 rounded border-rdm-bg-light bg-rdm-bg-dark text-rdm-primary focus:ring-rdm-primary"
              />
              <span className="text-sm text-rdm-text-primary">
                Validate max length
              </span>
            </label>

            {config.validateLength && (
              <Input
                label="Max Length"
                type="number"
                value={String(config.maxLength)}
                onChange={(e) =>
                  setConfig((s) => ({
                    ...s,
                    maxLength: parseInt(e.target.value, 10) || 255,
                  }))
                }
              />
            )}
          </CardBody>
        </Card>
      </div>

      {/* Footer */}
      <div className="border-t border-rdm-bg-light px-4 py-3 flex items-center gap-3">
        <Button variant="ghost" className="flex-1" onClick={onClose}>
          Cancel
        </Button>
        <Button variant="primary" className="flex-1" onClick={handleSave}>
          Apply Config
        </Button>
      </div>
    </div>
  );
}
