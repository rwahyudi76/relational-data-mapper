/**
 * rdm status — Check job execution status.
 *
 * Usage:
 *   rdm status                      — List recent jobs
 *   rdm status <job-id>             — Show detailed status for a job
 *   rdm status <job-id> --follow    — Stream live updates
 *   rdm status <job-id> --errors    — Show only error rows
 *
 * TODO: Implement actual API calls to GET /api/jobs.
 * TODO: Add --follow mode with live SSE/WebSocket streaming.
 * TODO: Add JSON/CSV export for error rows.
 */

import { Command } from 'commander';

export const statusCommand = new Command('status')
  .description('Check job execution status');

statusCommand
  .argument('[job-id]', 'Job ID to check (omit to list recent jobs)')
  .option('-f, --follow', 'Follow live updates')
  .option('-e, --errors', 'Show only error rows')
  .option('-l, --limit <n>', 'Number of recent jobs to show', '10')
  .action(async (jobId: string | undefined, options: {
    follow?: boolean;
    errors?: boolean;
    limit: string;
  }) => {
    if (!jobId) {
      // List recent jobs
      console.log('Recent jobs:');
      console.log('─────────────────────────────────────────────────────');

      // TODO: GET /api/jobs?limit={limit}&sort=created_at:desc
      // TODO: Display as table: ID | Mapping | Status | Rows | Duration | Created

      console.log('No jobs found. Use `rdm execute` to run a mapping.');
      return;
    }

    console.log(`Job: ${jobId}`);
    console.log('─────────────────────────────────────────────────────');

    // TODO: GET /api/jobs/{id}
    // TODO: Display: status, progress, rows processed/total, errors, duration, timestamps

    if (options.follow) {
      console.log('Streaming live updates...');
      // TODO: Connect to SSE endpoint /api/jobs/{id}/stream
      // TODO: Update progress display in-place
    }

    if (options.errors) {
      console.log('\nError rows:');
      // TODO: GET /api/jobs/{id}/errors?limit=50
      // TODO: Display: row_index, column, error_type, message
    }

    // Placeholder output
    console.log('  Status:    running');
    console.log('  Progress:  0/0 rows');
    console.log('  Errors:    0');
    console.log('  Duration:  0s');
  });
