export interface Job {
  id: string;
  mapping_project_id: string;
  workspace_id: string;
  status: JobStatus;
  type: JobType;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  progress: JobProgress;
  error_message: string | null;
  created_by: string;
}

export type JobStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';

export type JobType = 'preview' | 'full_sync' | 'incremental' | 'validation';

export interface JobProgress {
  total_rows: number;
  processed_rows: number;
  failed_rows: number;
  percentage: number;
  current_table: string | null;
  elapsed_seconds: number;
  estimated_remaining_seconds: number | null;
}

export interface JobLog {
  id: string;
  job_id: string;
  level: 'info' | 'warn' | 'error';
  message: string;
  details: Record<string, unknown> | null;
  timestamp: string;
}

export interface JobSummary {
  total_jobs: number;
  completed: number;
  failed: number;
  running: number;
  queued: number;
  avg_duration_seconds: number;
}
