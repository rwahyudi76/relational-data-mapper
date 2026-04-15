'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { cn } from '@/utils/cn';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Card, CardHeader, CardBody, CardFooter } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { FileUpload } from '@/components/FileUpload/FileUpload';
import { SheetBrowser } from '@/components/SheetBrowser/SheetBrowser';
import { SchemaViewer } from '@/components/SchemaViewer/SchemaViewer';
import type { DataSourceType, SchemaTable } from '@/types/mapping';
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Database,
  FileSpreadsheet,
  Globe,
  Upload,
  Table2,
  ChevronRight,
  Zap,
} from 'lucide-react';

type WizardStep = 'name' | 'source' | 'target' | 'review';

const steps: { key: WizardStep; label: string; icon: typeof Database }[] = [
  { key: 'name', label: 'Project Details', icon: Zap },
  { key: 'source', label: 'Data Source', icon: FileSpreadsheet },
  { key: 'target', label: 'Target Database', icon: Database },
  { key: 'review', label: 'Review & Create', icon: Check },
];

const sourceTypes: {
  type: DataSourceType;
  label: string;
  description: string;
  icon: typeof Database;
}[] = [
  {
    type: 'csv',
    label: 'CSV / Spreadsheet',
    description: 'Upload CSV, XLS, or XLSX files',
    icon: FileSpreadsheet,
  },
  {
    type: 'postgresql',
    label: 'PostgreSQL',
    description: 'Connect to a PostgreSQL database',
    icon: Database,
  },
  {
    type: 'mysql',
    label: 'MySQL',
    description: 'Connect to a MySQL database',
    icon: Database,
  },
  {
    type: 'mongodb',
    label: 'MongoDB',
    description: 'Connect to a MongoDB collection',
    icon: Database,
  },
  {
    type: 'api',
    label: 'REST API',
    description: 'Import data from a REST endpoint',
    icon: Globe,
  },
  {
    type: 'json',
    label: 'JSON File',
    description: 'Upload a JSON file',
    icon: FileSpreadsheet,
  },
];

export default function NewMappingPage() {
  const router = useRouter();
  const [currentStep, setCurrentStep] = useState<WizardStep>('name');
  const [isCreating, setIsCreating] = useState(false);
  const [showSheetBrowser, setShowSheetBrowser] = useState(false);

  // Form state
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [sourceType, setSourceType] = useState<DataSourceType | null>(null);
  const [targetType, setTargetType] = useState<DataSourceType | null>(null);

  // DB connection state
  const [dbHost, setDbHost] = useState('');
  const [dbPort, setDbPort] = useState('');
  const [dbName, setDbName] = useState('');
  const [dbUser, setDbUser] = useState('');

  const currentStepIndex = steps.findIndex((s) => s.key === currentStep);

  const canNext = (): boolean => {
    switch (currentStep) {
      case 'name':
        return name.trim().length > 0;
      case 'source':
        return sourceType !== null;
      case 'target':
        return targetType !== null;
      case 'review':
        return true;
      default:
        return false;
    }
  };

  const handleNext = () => {
    const nextIndex = currentStepIndex + 1;
    if (nextIndex < steps.length) {
      setCurrentStep(steps[nextIndex].key);
    }
  };

  const handleBack = () => {
    const prevIndex = currentStepIndex - 1;
    if (prevIndex >= 0) {
      setCurrentStep(steps[prevIndex].key);
    } else {
      router.push('/mappings');
    }
  };

  const handleCreate = async () => {
    setIsCreating(true);
    try {
      // TODO: API call to create mapping project
      await new Promise((r) => setTimeout(r, 1000));
      const newId = `mapping-${Date.now()}`;
      router.push(`/mappings/${newId}`);
    } catch {
      setIsCreating(false);
    }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      {/* Header */}
      <div className="flex items-center gap-3">
        <Button variant="ghost" size="sm" onClick={() => router.push('/mappings')}>
          <ArrowLeft className="h-4 w-4" />
        </Button>
        <div>
          <h1 className="text-2xl font-bold text-rdm-text-primary">
            New Mapping Project
          </h1>
          <p className="text-sm text-rdm-text-muted">
            Set up a new data mapping in a few steps.
          </p>
        </div>
      </div>

      {/* Step indicator */}
      <div className="flex items-center gap-2">
        {steps.map((step, idx) => {
          const isActive = step.key === currentStep;
          const isComplete = idx < currentStepIndex;
          const StepIcon = step.icon;

          return (
            <div key={step.key} className="flex items-center gap-2">
              {idx > 0 && (
                <div
                  className={cn(
                    'h-px w-8',
                    isComplete || isActive
                      ? 'bg-rdm-primary'
                      : 'bg-rdm-bg-light',
                  )}
                />
              )}
              <button
                onClick={() => {
                  if (idx <= currentStepIndex) setCurrentStep(step.key);
                }}
                disabled={idx > currentStepIndex}
                className={cn(
                  'flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-medium transition-all',
                  isActive
                    ? 'border-rdm-primary bg-rdm-primary/10 text-rdm-primary'
                    : isComplete
                      ? 'border-rdm-success bg-rdm-success/10 text-rdm-success'
                      : 'border-rdm-bg-light text-rdm-text-muted',
                )}
              >
                {isComplete ? (
                  <Check className="h-3.5 w-3.5" />
                ) : (
                  <StepIcon className="h-3.5 w-3.5" />
                )}
                {step.label}
              </button>
            </div>
          );
        })}
      </div>

      {/* Step content */}
      <Card>
        <CardBody className="space-y-6">
          {/* Step 1: Name */}
          {currentStep === 'name' && (
            <div className="space-y-4">
              <Input
                label="Project Name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g., Contact Import Q1 2026"
                autoFocus
              />
              <div>
                <label className="mb-1.5 block text-sm font-medium text-rdm-text-primary">
                  Description (optional)
                </label>
                <textarea
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Describe the purpose of this mapping..."
                  rows={3}
                  className={cn(
                    'w-full rounded-lg border border-rdm-bg-light bg-rdm-bg-surface px-3 py-2.5 text-sm text-rdm-text-primary',
                    'placeholder:text-rdm-text-muted/60',
                    'focus:border-rdm-primary focus:outline-none focus:ring-2 focus:ring-rdm-primary/50',
                  )}
                />
              </div>
            </div>
          )}

          {/* Step 2: Source */}
          {currentStep === 'source' && (
            <div className="space-y-6">
              <div>
                <h3 className="text-sm font-semibold text-rdm-text-primary mb-3">
                  Select Data Source Type
                </h3>
                <div className="grid grid-cols-2 gap-3">
                  {sourceTypes.map(({ type, label, description: desc, icon: Icon }) => (
                    <button
                      key={type}
                      className={cn(
                        'flex items-start gap-3 rounded-xl border p-4 text-left transition-all',
                        sourceType === type
                          ? 'border-rdm-primary bg-rdm-primary/5 ring-2 ring-rdm-primary/30'
                          : 'border-rdm-bg-light hover:border-rdm-primary/50',
                      )}
                      onClick={() => setSourceType(type)}
                    >
                      <div
                        className={cn(
                          'rounded-lg p-2',
                          sourceType === type
                            ? 'bg-rdm-primary/10 text-rdm-primary'
                            : 'bg-rdm-bg-light text-rdm-text-muted',
                        )}
                      >
                        <Icon className="h-5 w-5" />
                      </div>
                      <div>
                        <p className="text-sm font-medium text-rdm-text-primary">
                          {label}
                        </p>
                        <p className="mt-0.5 text-xs text-rdm-text-muted">
                          {desc}
                        </p>
                      </div>
                    </button>
                  ))}
                </div>
              </div>

              {/* Source config */}
              {sourceType === 'csv' && (
                <div className="space-y-4">
                  <FileUpload onUpload={async () => {}} maxFiles={1} />
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setShowSheetBrowser(true)}
                    leftIcon={<Table2 className="h-4 w-4" />}
                  >
                    Browse Existing Uploads
                  </Button>
                </div>
              )}

              {sourceType &&
                ['postgresql', 'mysql', 'mongodb'].includes(sourceType) && (
                  <div className="grid grid-cols-2 gap-4">
                    <Input
                      label="Host"
                      value={dbHost}
                      onChange={(e) => setDbHost(e.target.value)}
                      placeholder="localhost"
                    />
                    <Input
                      label="Port"
                      value={dbPort}
                      onChange={(e) => setDbPort(e.target.value)}
                      placeholder={
                        sourceType === 'postgresql'
                          ? '5432'
                          : sourceType === 'mysql'
                            ? '3306'
                            : '27017'
                      }
                    />
                    <Input
                      label="Database"
                      value={dbName}
                      onChange={(e) => setDbName(e.target.value)}
                      placeholder="my_database"
                    />
                    <Input
                      label="Username"
                      value={dbUser}
                      onChange={(e) => setDbUser(e.target.value)}
                      placeholder="admin"
                    />
                  </div>
                )}

              {sourceType === 'api' && (
                <Input
                  label="API Endpoint URL"
                  placeholder="https://api.example.com/data"
                />
              )}
            </div>
          )}

          {/* Step 3: Target */}
          {currentStep === 'target' && (
            <div className="space-y-6">
              <div>
                <h3 className="text-sm font-semibold text-rdm-text-primary mb-3">
                  Select Target Database
                </h3>
                <div className="grid grid-cols-2 gap-3">
                  {sourceTypes
                    .filter((s) =>
                      ['postgresql', 'mysql', 'mongodb'].includes(s.type),
                    )
                    .map(({ type, label, description: desc, icon: Icon }) => (
                      <button
                        key={type}
                        className={cn(
                          'flex items-start gap-3 rounded-xl border p-4 text-left transition-all',
                          targetType === type
                            ? 'border-rdm-secondary bg-rdm-secondary/5 ring-2 ring-rdm-secondary/30'
                            : 'border-rdm-bg-light hover:border-rdm-secondary/50',
                        )}
                        onClick={() => setTargetType(type)}
                      >
                        <div
                          className={cn(
                            'rounded-lg p-2',
                            targetType === type
                              ? 'bg-rdm-secondary/10 text-rdm-secondary'
                              : 'bg-rdm-bg-light text-rdm-text-muted',
                          )}
                        >
                          <Icon className="h-5 w-5" />
                        </div>
                        <div>
                          <p className="text-sm font-medium text-rdm-text-primary">
                            {label}
                          </p>
                          <p className="mt-0.5 text-xs text-rdm-text-muted">
                            {desc}
                          </p>
                        </div>
                      </button>
                    ))}
                </div>
              </div>

              {targetType && (
                <div className="grid grid-cols-2 gap-4">
                  <Input label="Host" placeholder="localhost" />
                  <Input
                    label="Port"
                    placeholder={
                      targetType === 'postgresql'
                        ? '5432'
                        : targetType === 'mysql'
                          ? '3306'
                          : '27017'
                    }
                  />
                  <Input label="Database" placeholder="target_db" />
                  <Input label="Username" placeholder="admin" />
                </div>
              )}
            </div>
          )}

          {/* Step 4: Review */}
          {currentStep === 'review' && (
            <div className="space-y-4">
              <h3 className="text-sm font-semibold text-rdm-text-primary">
                Review Your Configuration
              </h3>
              <div className="space-y-3">
                <ReviewRow label="Project Name" value={name} />
                <ReviewRow
                  label="Description"
                  value={description || '(none)'}
                />
                <ReviewRow
                  label="Source Type"
                  value={
                    sourceType
                      ? sourceTypes.find((s) => s.type === sourceType)?.label ||
                        sourceType
                      : '-'
                  }
                />
                <ReviewRow
                  label="Target Type"
                  value={
                    targetType
                      ? sourceTypes.find((s) => s.type === targetType)?.label ||
                        targetType
                      : '-'
                  }
                />
              </div>
            </div>
          )}
        </CardBody>

        <CardFooter>
          <Button variant="ghost" onClick={handleBack}>
            {currentStepIndex === 0 ? 'Cancel' : 'Back'}
          </Button>
          {currentStep === 'review' ? (
            <Button
              variant="primary"
              onClick={handleCreate}
              isLoading={isCreating}
              leftIcon={<Check className="h-4 w-4" />}
            >
              Create Mapping
            </Button>
          ) : (
            <Button
              variant="primary"
              onClick={handleNext}
              disabled={!canNext()}
              rightIcon={<ArrowRight className="h-4 w-4" />}
            >
              Next
            </Button>
          )}
        </CardFooter>
      </Card>

      {/* Sheet browser modal */}
      <SheetBrowser
        isOpen={showSheetBrowser}
        onClose={() => setShowSheetBrowser(false)}
        files={[]}
        onSelectSheet={() => {}}
      />
    </div>
  );
}

function ReviewRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between rounded-lg border border-rdm-bg-light px-4 py-3">
      <span className="text-sm text-rdm-text-muted">{label}</span>
      <span className="text-sm font-medium text-rdm-text-primary">{value}</span>
    </div>
  );
}
