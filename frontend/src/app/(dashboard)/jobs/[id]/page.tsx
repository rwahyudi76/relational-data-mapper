'use client';

import { useState, useEffect, useCallback } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { JobDetail } from '@/components/JobDashboard/JobDetail';
import { JobErrors } from '@/components/JobDashboard/JobErrors';
import { DataPreviewCompare } from '@/components/DataPreview/DataPreviewCompare';
import { Spinner } from '@/components/ui/Spinner';
import { Button } from '@/components/ui/Button';
import { cn } from '@/utils/cn';
import type { Job, JobLog } from '@/types/job';
import { useSSE } from '@/hooks/useSSE';
import {
  FileWarning,
  Columns,
  BarChart3,
} from 'lucide-react';

type Tab = 'details' | 'errors' | 'preview';

export default function JobDetailPage() {
  const params = useParams();
  const router = useRouter();
  const jobId = params.id as string;

  const [job, setJob] = useState<Job | null>(null);
  const [logs, setLogs] = useState<JobLog[]>([]);
  const [activeTab, setActiveTab] = useState<Tab>('details');
  const [isLoading, setIsLoading] = useState(true);

  // SSE for real-time updates
  const { disconnect } = useSSE({
    url: `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/api/jobs/${jobId}/stream`,
    enabled: job?.status === 'running' || job?.status === 'queued',
    onMessage: (event) => {
      try {
        const data = JSON.parse(event.data);
        if (data.type === 'progress') {
          setJob((prev) =>
            prev ? { ...prev, progress: data.progress, status: data.status } : prev,
          );
        }
        if (data.type === 'log') {
          setLogs((prev) => [...prev, data.log]);
        }
        if (data.type === 'complete') {
          setJob((prev) =>
            prev
              ? {
                  ...prev,
                  status: data.status,
                  completed_at: data.completed_at,
                  error_message: data.error_message,
                  progress: data.progress,
                }
              : prev,
          );
        }
      } catch {
        // Ignore malformed SSE data
      }
    },
  });

  useEffect(() => {
    // Simulate job load
    const timer = setTimeout(() => {
      const mockJob: Job = {
        id: jobId,
        mapping_project_id: 'mapping-1',
        workspace_id: 'ws-1',
        status: 'completed',
        type: 'full_sync',
        started_at: new Date(Date.now() - 120000).toISOString(),
        completed_at: new Date().toISOString(),
        created_at: new Date(Date.now() - 180000).toISOString(),
        progress: {
          total_rows: 15000,
          processed_rows: 15000,
          failed_rows: 23,
          percentage: 100,
          current_table: null,
          elapsed_seconds: 120,
          estimated_remaining_seconds: null,
        },
        error_message: null,
        created_by: 'user-1',
      };

      const mockLogs: JobLog[] = [
        {
          id: 'log-1',
          job_id: jobId,
          level: 'info',
          message: 'Job started. Processing 15,000 rows.',
          details: null,
          timestamp: new Date(Date.now() - 120000).toISOString(),
        },
        {
          id: 'log-2',
          job_id: jobId,
          level: 'info',
          message: 'Batch 1/30 processed (500 rows)',
          details: null,
          timestamp: new Date(Date.now() - 110000).toISOString(),
        },
        {
          id: 'log-3',
          job_id: jobId,
          level: 'warn',
          message: '12 rows have type mismatch on column "email"',
          details: null,
          timestamp: new Date(Date.now() - 80000).toISOString(),
        },
        {
          id: 'log-4',
          job_id: jobId,
          level: 'error',
          message: '11 rows failed: null violation on "full_name"',
          details: null,
          timestamp: new Date(Date.now() - 50000).toISOString(),
        },
        {
          id: 'log-5',
          job_id: jobId,
          level: 'info',
          message: 'Job completed. 14,977 rows inserted, 23 failed.',
          details: null,
          timestamp: new Date().toISOString(),
        },
      ];

      setJob(mockJob);
      setLogs(mockLogs);
      setIsLoading(false);
    }, 500);

    return () => {
      clearTimeout(timer);
      disconnect();
    };
  }, [jobId, disconnect]);

  const handleRetry = useCallback(() => {
    // TODO: API call to retry job
  }, []);

  const handleCancel = useCallback(() => {
    // TODO: API call to cancel job
  }, []);

  if (isLoading || !job) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner size="lg" label="Loading job details..." />
      </div>
    );
  }

  const tabs: { key: Tab; label: string; icon: typeof FileWarning; count?: number }[] = [
    { key: 'details', label: 'Details', icon: BarChart3 },
    {
      key: 'errors',
      label: 'Errors',
      icon: FileWarning,
      count: job.progress.failed_rows,
    },
    { key: 'preview', label: 'Data Preview', icon: Columns },
  ];

  return (
    <div className="space-y-4">
      {/* Tabs */}
      <div className="flex items-center gap-1 border-b border-rdm-bg-light">
        {tabs.map((tab) => {
          const Icon = tab.icon;
          return (
            <button
              key={tab.key}
              className={cn(
                'flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition-colors',
                activeTab === tab.key
                  ? 'border-rdm-primary text-rdm-primary'
                  : 'border-transparent text-rdm-text-muted hover:text-rdm-text-primary hover:border-rdm-bg-light',
              )}
              onClick={() => setActiveTab(tab.key)}
            >
              <Icon className="h-4 w-4" />
              {tab.label}
              {tab.count !== undefined && tab.count > 0 && (
                <span className="ml-1 rounded-full bg-rdm-error/15 px-1.5 py-0.5 text-xs font-semibold text-rdm-error">
                  {tab.count}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Tab content */}
      {activeTab === 'details' && (
        <JobDetail
          job={job}
          logs={logs}
          onBack={() => router.push('/jobs')}
          onRetry={job.status === 'failed' ? handleRetry : undefined}
          onCancel={
            job.status === 'running' || job.status === 'queued'
              ? handleCancel
              : undefined
          }
        />
      )}

      {activeTab === 'errors' && (
        <JobErrors
          errors={
            job.progress.failed_rows > 0
              ? [
                  {
                    id: 'err-1',
                    row_number: 142,
                    column: 'full_name',
                    error_type: 'null_violation',
                    message:
                      'Column "full_name" cannot be NULL, but source fields "first_name" and "last_name" are both empty.',
                    source_value: null,
                    expected_type: 'VARCHAR(200)',
                    row_data: {
                      id: 142,
                      first_name: null,
                      last_name: null,
                      email: 'unknown@test.com',
                      phone: '+1234567890',
                      created_date: '2025-01-15',
                    },
                  },
                  {
                    id: 'err-2',
                    row_number: 3891,
                    column: 'email_address',
                    error_type: 'type_mismatch',
                    message:
                      'Value "not-an-email" does not match expected email format.',
                    source_value: 'not-an-email',
                    expected_type: 'VARCHAR(255)',
                    row_data: {
                      id: 3891,
                      first_name: 'John',
                      last_name: 'Doe',
                      email: 'not-an-email',
                      phone: null,
                      created_date: '2025-03-20',
                    },
                  },
                ]
              : []
          }
        />
      )}

      {activeTab === 'preview' && (
        <DataPreviewCompare
          sourceColumns={[
            { name: 'first_name', type: 'VARCHAR' },
            { name: 'last_name', type: 'VARCHAR' },
            { name: 'email', type: 'VARCHAR' },
          ]}
          targetColumns={[
            { name: 'full_name', type: 'VARCHAR' },
            { name: 'email_address', type: 'VARCHAR' },
          ]}
          sourceRows={[
            { first_name: 'John', last_name: 'Doe', email: 'john@example.com' },
            { first_name: 'Jane', last_name: 'Smith', email: 'jane@example.com' },
          ]}
          targetRows={[
            { full_name: 'John Doe', email_address: 'john@example.com' },
            { full_name: 'Jane Smith', email_address: 'jane@example.com' },
          ]}
          mappings={[
            { source: 'first_name', target: 'full_name' },
            { source: 'email', target: 'email_address' },
          ]}
        />
      )}
    </div>
  );
}
