'use client';

import { useState, useMemo } from 'react';
import { cn } from '@/utils/cn';
import { Card, CardHeader, CardBody } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Spinner } from '@/components/ui/Spinner';
import { EmptyState } from '@/components/ui/EmptyState';
import type { Job, JobStatus, JobType } from '@/types/job';
import { formatDistanceToNow, format } from 'date-fns';
import {
  Play,
  Search,
  Filter,
  RefreshCw,
  CheckCircle2,
  XCircle,
  Clock,
  Loader2,
  Ban,
  ChevronRight,
  Activity,
} from 'lucide-react';

interface JobDashboardProps {
  jobs: Job[];
  isLoading?: boolean;
  onRefresh?: () => void;
  onViewJob: (jobId: string) => void;
  onCancelJob?: (jobId: string) => void;
  className?: string;
}

const statusConfig: Record<
  JobStatus,
  {
    icon: typeof CheckCircle2;
    variant: 'success' | 'error' | 'warning' | 'info' | 'neutral';
    label: string;
  }
> = {
  completed: { icon: CheckCircle2, variant: 'success', label: 'Completed' },
  failed: { icon: XCircle, variant: 'error', label: 'Failed' },
  running: { icon: Loader2, variant: 'info', label: 'Running' },
  queued: { icon: Clock, variant: 'neutral', label: 'Queued' },
  cancelled: { icon: Ban, variant: 'warning', label: 'Cancelled' },
};

const typeLabels: Record<JobType, string> = {
  preview: 'Preview',
  full_sync: 'Full Sync',
  incremental: 'Incremental',
  validation: 'Validation',
};

function formatDuration(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`;
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}

export function JobDashboard({
  jobs,
  isLoading = false,
  onRefresh,
  onViewJob,
  onCancelJob,
  className,
}: JobDashboardProps) {
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<JobStatus | 'all'>('all');
  const [typeFilter, setTypeFilter] = useState<JobType | 'all'>('all');

  const filtered = useMemo(() => {
    let result = [...jobs];

    if (statusFilter !== 'all') {
      result = result.filter((j) => j.status === statusFilter);
    }

    if (typeFilter !== 'all') {
      result = result.filter((j) => j.type === typeFilter);
    }

    if (search.trim()) {
      const q = search.toLowerCase();
      result = result.filter(
        (j) =>
          j.id.toLowerCase().includes(q) ||
          j.mapping_project_id.toLowerCase().includes(q),
      );
    }

    // Most recent first
    result.sort(
      (a, b) =>
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
    );

    return result;
  }, [jobs, search, statusFilter, typeFilter]);

  const stats = useMemo(() => {
    return {
      total: jobs.length,
      running: jobs.filter((j) => j.status === 'running').length,
      queued: jobs.filter((j) => j.status === 'queued').length,
      completed: jobs.filter((j) => j.status === 'completed').length,
      failed: jobs.filter((j) => j.status === 'failed').length,
    };
  }, [jobs]);

  return (
    <div className={cn('space-y-4', className)}>
      {/* Stats bar */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <MiniStat
          label="Running"
          value={stats.running}
          icon={<Activity className="h-4 w-4" />}
          variant="info"
        />
        <MiniStat
          label="Queued"
          value={stats.queued}
          icon={<Clock className="h-4 w-4" />}
          variant="neutral"
        />
        <MiniStat
          label="Completed"
          value={stats.completed}
          icon={<CheckCircle2 className="h-4 w-4" />}
          variant="success"
        />
        <MiniStat
          label="Failed"
          value={stats.failed}
          icon={<XCircle className="h-4 w-4" />}
          variant="error"
        />
      </div>

      {/* Toolbar */}
      <div className="flex items-center gap-3">
        <div className="flex-1">
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search jobs..."
            leftIcon={<Search className="h-4 w-4" />}
          />
        </div>

        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as JobStatus | 'all')}
          className="rounded-lg border border-rdm-bg-light bg-rdm-bg-surface px-3 py-2.5 text-sm text-rdm-text-primary focus:border-rdm-primary focus:outline-none focus:ring-2 focus:ring-rdm-primary/50"
        >
          <option value="all">All Status</option>
          <option value="running">Running</option>
          <option value="queued">Queued</option>
          <option value="completed">Completed</option>
          <option value="failed">Failed</option>
          <option value="cancelled">Cancelled</option>
        </select>

        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value as JobType | 'all')}
          className="rounded-lg border border-rdm-bg-light bg-rdm-bg-surface px-3 py-2.5 text-sm text-rdm-text-primary focus:border-rdm-primary focus:outline-none focus:ring-2 focus:ring-rdm-primary/50"
        >
          <option value="all">All Types</option>
          <option value="preview">Preview</option>
          <option value="full_sync">Full Sync</option>
          <option value="incremental">Incremental</option>
          <option value="validation">Validation</option>
        </select>

        {onRefresh && (
          <Button
            variant="ghost"
            size="sm"
            onClick={onRefresh}
            isLoading={isLoading}
          >
            <RefreshCw className="h-4 w-4" />
          </Button>
        )}
      </div>

      {/* Job list */}
      {isLoading && jobs.length === 0 ? (
        <div className="flex items-center justify-center py-16">
          <Spinner label="Loading jobs..." />
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={<Play className="h-8 w-8" />}
          title="No jobs found"
          description={
            search || statusFilter !== 'all' || typeFilter !== 'all'
              ? 'Try adjusting your filters.'
              : 'Run a mapping to see jobs here.'
          }
        />
      ) : (
        <div className="space-y-2">
          {filtered.map((job) => (
            <JobRow
              key={job.id}
              job={job}
              onClick={() => onViewJob(job.id)}
              onCancel={onCancelJob ? () => onCancelJob(job.id) : undefined}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function MiniStat({
  label,
  value,
  icon,
  variant,
}: {
  label: string;
  value: number;
  icon: React.ReactNode;
  variant: 'success' | 'error' | 'info' | 'neutral';
}) {
  const bgMap = {
    info: 'bg-rdm-primary/10 text-rdm-primary',
    success: 'bg-rdm-success/10 text-rdm-success',
    error: 'bg-rdm-error/10 text-rdm-error',
    neutral: 'bg-rdm-bg-light text-rdm-text-muted',
  };

  return (
    <Card>
      <CardBody className="flex items-center gap-3 py-3">
        <div className={cn('rounded-lg p-2', bgMap[variant])}>{icon}</div>
        <div>
          <p className="text-xl font-bold text-rdm-text-primary">{value}</p>
          <p className="text-xs text-rdm-text-muted">{label}</p>
        </div>
      </CardBody>
    </Card>
  );
}

function JobRow({
  job,
  onClick,
  onCancel,
}: {
  job: Job;
  onClick: () => void;
  onCancel?: () => void;
}) {
  const config = statusConfig[job.status];
  const StatusIcon = config.icon;
  const isActive = job.status === 'running' || job.status === 'queued';

  return (
    <Card
      className="cursor-pointer transition-all hover:border-rdm-primary/50 hover:shadow-xl"
      onClick={onClick}
    >
      <CardBody className="flex items-center gap-4">
        {/* Status icon */}
        <div
          className={cn(
            'rounded-lg p-2',
            config.variant === 'success' && 'bg-rdm-success/10',
            config.variant === 'error' && 'bg-rdm-error/10',
            config.variant === 'info' && 'bg-rdm-primary/10',
            config.variant === 'neutral' && 'bg-rdm-bg-light',
            config.variant === 'warning' && 'bg-rdm-warning/10',
          )}
        >
          <StatusIcon
            className={cn(
              'h-5 w-5',
              config.variant === 'success' && 'text-rdm-success',
              config.variant === 'error' && 'text-rdm-error',
              config.variant === 'info' && 'text-rdm-primary animate-spin',
              config.variant === 'neutral' && 'text-rdm-text-muted',
              config.variant === 'warning' && 'text-rdm-warning',
            )}
          />
        </div>

        {/* Job info */}
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold text-rdm-text-primary truncate">
              Job {job.id.slice(0, 8)}
            </span>
            <Badge variant={config.variant} size="sm" dot>
              {config.label}
            </Badge>
            <Badge variant="neutral" size="sm">
              {typeLabels[job.type]}
            </Badge>
          </div>
          <div className="flex items-center gap-3 mt-1 text-xs text-rdm-text-muted">
            <span>
              {formatDistanceToNow(new Date(job.created_at), {
                addSuffix: true,
              })}
            </span>
            {job.progress.elapsed_seconds > 0 && (
              <span>Duration: {formatDuration(job.progress.elapsed_seconds)}</span>
            )}
            <span>
              {job.progress.processed_rows.toLocaleString()} /{' '}
              {job.progress.total_rows.toLocaleString()} rows
            </span>
          </div>
        </div>

        {/* Progress bar (for running/queued) */}
        {isActive && (
          <div className="w-32">
            <div className="flex items-center justify-between mb-1">
              <span className="text-xs text-rdm-text-muted">
                {Math.round(job.progress.percentage)}%
              </span>
              {job.progress.estimated_remaining_seconds && (
                <span className="text-xs text-rdm-text-muted">
                  ~{formatDuration(job.progress.estimated_remaining_seconds)}
                </span>
              )}
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-rdm-bg-light">
              <div
                className={cn(
                  'h-full rounded-full transition-all duration-500',
                  job.status === 'running'
                    ? 'bg-rdm-primary'
                    : 'bg-rdm-text-muted',
                )}
                style={{ width: `${job.progress.percentage}%` }}
              />
            </div>
          </div>
        )}

        {/* Failed row count */}
        {job.progress.failed_rows > 0 && (
          <Badge variant="error" size="sm">
            {job.progress.failed_rows} errors
          </Badge>
        )}

        {/* Cancel button for active jobs */}
        {isActive && onCancel && (
          <Button
            variant="ghost"
            size="sm"
            onClick={(e) => {
              e.stopPropagation();
              onCancel();
            }}
          >
            <Ban className="h-3.5 w-3.5" />
          </Button>
        )}

        <ChevronRight className="h-4 w-4 shrink-0 text-rdm-text-muted" />
      </CardBody>
    </Card>
  );
}
