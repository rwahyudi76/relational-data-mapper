'use client';

import { cn } from '@/utils/cn';
import { Card, CardHeader, CardBody } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import type { Job, JobLog, JobStatus } from '@/types/job';
import { format, formatDistanceToNow } from 'date-fns';
import {
  CheckCircle2,
  XCircle,
  Clock,
  Loader2,
  Ban,
  Activity,
  Timer,
  Database,
  AlertTriangle,
  RotateCcw,
  ArrowLeft,
  FileText,
} from 'lucide-react';

interface JobDetailProps {
  job: Job;
  logs: JobLog[];
  onBack: () => void;
  onRetry?: () => void;
  onCancel?: () => void;
  className?: string;
}

const statusConfig: Record<
  JobStatus,
  {
    icon: typeof CheckCircle2;
    variant: 'success' | 'error' | 'warning' | 'info' | 'neutral';
    label: string;
    color: string;
  }
> = {
  completed: {
    icon: CheckCircle2,
    variant: 'success',
    label: 'Completed',
    color: 'text-rdm-success',
  },
  failed: {
    icon: XCircle,
    variant: 'error',
    label: 'Failed',
    color: 'text-rdm-error',
  },
  running: {
    icon: Loader2,
    variant: 'info',
    label: 'Running',
    color: 'text-rdm-primary',
  },
  queued: {
    icon: Clock,
    variant: 'neutral',
    label: 'Queued',
    color: 'text-rdm-text-muted',
  },
  cancelled: {
    icon: Ban,
    variant: 'warning',
    label: 'Cancelled',
    color: 'text-rdm-warning',
  },
};

function formatDuration(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600)
    return `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`;
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}

export function JobDetail({
  job,
  logs,
  onBack,
  onRetry,
  onCancel,
  className,
}: JobDetailProps) {
  const config = statusConfig[job.status];
  const StatusIcon = config.icon;
  const isActive = job.status === 'running' || job.status === 'queued';
  const successRate =
    job.progress.total_rows > 0
      ? (
          ((job.progress.processed_rows - job.progress.failed_rows) /
            job.progress.total_rows) *
          100
        ).toFixed(1)
      : '0';

  return (
    <div className={cn('space-y-4', className)}>
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Button variant="ghost" size="sm" onClick={onBack}>
            <ArrowLeft className="h-4 w-4" />
          </Button>
          <div>
            <h2 className="text-lg font-bold text-rdm-text-primary">
              Job {job.id.slice(0, 8)}
            </h2>
            <p className="text-sm text-rdm-text-muted">
              Created{' '}
              {formatDistanceToNow(new Date(job.created_at), {
                addSuffix: true,
              })}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {job.status === 'failed' && onRetry && (
            <Button
              variant="primary"
              size="sm"
              onClick={onRetry}
              leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
            >
              Retry
            </Button>
          )}
          {isActive && onCancel && (
            <Button
              variant="danger"
              size="sm"
              onClick={onCancel}
              leftIcon={<Ban className="h-3.5 w-3.5" />}
            >
              Cancel
            </Button>
          )}
        </div>
      </div>

      {/* Status + Progress */}
      <Card>
        <CardBody>
          <div className="flex items-center gap-4">
            <div
              className={cn(
                'rounded-xl p-3',
                config.variant === 'success' && 'bg-rdm-success/10',
                config.variant === 'error' && 'bg-rdm-error/10',
                config.variant === 'info' && 'bg-rdm-primary/10',
                config.variant === 'neutral' && 'bg-rdm-bg-light',
                config.variant === 'warning' && 'bg-rdm-warning/10',
              )}
            >
              <StatusIcon
                className={cn(
                  'h-8 w-8',
                  config.color,
                  job.status === 'running' && 'animate-spin',
                )}
              />
            </div>
            <div className="flex-1">
              <div className="flex items-center gap-2 mb-2">
                <Badge variant={config.variant} size="md" dot>
                  {config.label}
                </Badge>
                <Badge variant="neutral" size="sm">
                  {job.type.replace('_', ' ')}
                </Badge>
              </div>
              <div className="h-3 w-full overflow-hidden rounded-full bg-rdm-bg-light">
                <div
                  className={cn(
                    'h-full rounded-full transition-all duration-500',
                    job.status === 'completed' && 'bg-rdm-success',
                    job.status === 'failed' && 'bg-rdm-error',
                    job.status === 'running' && 'bg-rdm-primary',
                    job.status === 'queued' && 'bg-rdm-text-muted',
                    job.status === 'cancelled' && 'bg-rdm-warning',
                  )}
                  style={{ width: `${job.progress.percentage}%` }}
                />
              </div>
              <p className="mt-1 text-xs text-rdm-text-muted">
                {Math.round(job.progress.percentage)}% complete
                {job.progress.current_table &&
                  ` - Processing: ${job.progress.current_table}`}
              </p>
            </div>
          </div>
        </CardBody>
      </Card>

      {/* Stats grid */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <StatTile
          icon={<Database className="h-4 w-4" />}
          label="Total Rows"
          value={job.progress.total_rows.toLocaleString()}
        />
        <StatTile
          icon={<CheckCircle2 className="h-4 w-4" />}
          label="Processed"
          value={job.progress.processed_rows.toLocaleString()}
          sub={`${successRate}% success`}
        />
        <StatTile
          icon={<AlertTriangle className="h-4 w-4" />}
          label="Failed Rows"
          value={job.progress.failed_rows.toLocaleString()}
          variant={job.progress.failed_rows > 0 ? 'error' : 'neutral'}
        />
        <StatTile
          icon={<Timer className="h-4 w-4" />}
          label="Duration"
          value={formatDuration(job.progress.elapsed_seconds)}
          sub={
            job.progress.estimated_remaining_seconds
              ? `~${formatDuration(job.progress.estimated_remaining_seconds)} remaining`
              : undefined
          }
        />
      </div>

      {/* Error message */}
      {job.error_message && (
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <XCircle className="h-4 w-4 text-rdm-error" />
              <h3 className="text-sm font-semibold text-rdm-error">
                Error Details
              </h3>
            </div>
          </CardHeader>
          <CardBody>
            <pre className="rounded-lg bg-rdm-bg-dark p-4 text-sm text-rdm-error font-mono whitespace-pre-wrap">
              {job.error_message}
            </pre>
          </CardBody>
        </Card>
      )}

      {/* Timestamps */}
      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <Clock className="h-4 w-4 text-rdm-text-muted" />
            <h3 className="text-sm font-semibold text-rdm-text-primary">
              Timeline
            </h3>
          </div>
        </CardHeader>
        <CardBody>
          <div className="space-y-3">
            <TimelineRow
              label="Created"
              timestamp={job.created_at}
              active={true}
            />
            {job.started_at && (
              <TimelineRow
                label="Started"
                timestamp={job.started_at}
                active={true}
              />
            )}
            {job.completed_at && (
              <TimelineRow
                label={
                  job.status === 'completed'
                    ? 'Completed'
                    : job.status === 'failed'
                      ? 'Failed'
                      : 'Ended'
                }
                timestamp={job.completed_at}
                active={true}
                variant={
                  job.status === 'completed'
                    ? 'success'
                    : job.status === 'failed'
                      ? 'error'
                      : 'neutral'
                }
              />
            )}
          </div>
        </CardBody>
      </Card>

      {/* Logs */}
      {logs.length > 0 && (
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-rdm-text-muted" />
              <h3 className="text-sm font-semibold text-rdm-text-primary">
                Logs
              </h3>
              <Badge variant="neutral" size="sm">
                {logs.length}
              </Badge>
            </div>
          </CardHeader>
          <CardBody className="p-0">
            <div className="max-h-[300px] overflow-y-auto">
              {logs.map((log) => (
                <div
                  key={log.id}
                  className={cn(
                    'flex gap-3 border-b border-rdm-bg-light/50 px-4 py-2 text-xs',
                    log.level === 'error' && 'bg-rdm-error/5',
                    log.level === 'warn' && 'bg-rdm-warning/5',
                  )}
                >
                  <span className="shrink-0 text-rdm-text-muted font-mono">
                    {format(new Date(log.timestamp), 'HH:mm:ss.SSS')}
                  </span>
                  <Badge
                    variant={
                      log.level === 'error'
                        ? 'error'
                        : log.level === 'warn'
                          ? 'warning'
                          : 'neutral'
                    }
                    size="sm"
                  >
                    {log.level}
                  </Badge>
                  <span className="flex-1 text-rdm-text-primary">
                    {log.message}
                  </span>
                </div>
              ))}
            </div>
          </CardBody>
        </Card>
      )}
    </div>
  );
}

function StatTile({
  icon,
  label,
  value,
  sub,
  variant = 'neutral',
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  sub?: string;
  variant?: 'neutral' | 'error';
}) {
  return (
    <Card>
      <CardBody>
        <div className="flex items-start gap-2">
          <div
            className={cn(
              'rounded-lg p-1.5',
              variant === 'error'
                ? 'bg-rdm-error/10 text-rdm-error'
                : 'bg-rdm-bg-light text-rdm-text-muted',
            )}
          >
            {icon}
          </div>
          <div>
            <p className="text-lg font-bold text-rdm-text-primary">{value}</p>
            <p className="text-xs text-rdm-text-muted">{label}</p>
            {sub && <p className="text-[10px] text-rdm-text-muted mt-0.5">{sub}</p>}
          </div>
        </div>
      </CardBody>
    </Card>
  );
}

function TimelineRow({
  label,
  timestamp,
  active,
  variant = 'neutral',
}: {
  label: string;
  timestamp: string;
  active: boolean;
  variant?: 'neutral' | 'success' | 'error';
}) {
  const dotColor = {
    neutral: 'bg-rdm-text-muted',
    success: 'bg-rdm-success',
    error: 'bg-rdm-error',
  };

  return (
    <div className="flex items-center gap-3">
      <div
        className={cn(
          'h-2.5 w-2.5 rounded-full',
          active ? dotColor[variant] : 'bg-rdm-bg-light',
        )}
      />
      <span className="text-sm font-medium text-rdm-text-primary w-24">
        {label}
      </span>
      <span className="text-sm text-rdm-text-muted">
        {format(new Date(timestamp), 'PPpp')}
      </span>
    </div>
  );
}
