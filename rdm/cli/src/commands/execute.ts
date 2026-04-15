/**
 * rdm execute — Run ETL jobs.
 *
 * Usage:
 *   rdm execute <mapping-id> [--dry-run] [--batch-size <n>] [--mode <mode>]
 *   rdm execute --pipeline <pipeline-id>
 *
 * TODO: Implement actual API calls to POST /api/jobs.
 * TODO: Add real-time progress display using ora spinner.
 * TODO: Support streaming job events via SSE/WebSocket.
 */

import { Command } from 'commander';

export const executeCommand = new Command('execute')
  .description('Execute an ETL job');

executeCommand
  .argument('<mapping-id>', 'Mapping ID to execute')
  .option('-d, --dry-run', 'Preview without writing to target')
  .option('-b, --batch-size <size>', 'Rows per batch', '500')
  .option('-m, --mode <mode>', 'Execution mode: full, incremental', 'full')
  .option('--pipeline <pipeline-id>', 'Execute a pipeline instead of a single mapping')
  .option('--no-progress', 'Disable progress output')
  .action(async (mappingId: string, options: {
    dryRun?: boolean;
    batchSize: string;
    mode: string;
    pipeline?: string;
    progress?: boolean;
  }) => {
    const batchSize = parseInt(options.batchSize, 10);
    console.log(`Executing mapping ${mappingId}...`);
    console.log(`  Mode: ${options.mode}`);
    console.log(`  Batch size: ${batchSize}`);
    console.log(`  Dry run: ${options.dryRun ? 'YES' : 'NO'}`);

    if (options.dryRun) {
      // TODO: POST /api/jobs/dry-run { mapping_id, batch_size }
      console.log('\n--- DRY RUN RESULTS ---');
      console.log('Rows to process: <count>');
      console.log('Estimated time: <estimate>');
      console.log('Potential issues: <list>');
      return;
    }

    // TODO: POST /api/jobs { mapping_id, batch_size, mode }
    // TODO: Poll GET /api/jobs/{id}/status for progress
    // TODO: Display real-time progress bar using ora
    // TODO: Show final summary (rows processed, errors, duration)

    console.log('\nJob submitted. Use `rdm status <job-id>` to track progress.');
  });
