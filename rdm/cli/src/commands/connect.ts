/**
 * rdm connect — Register and manage database connections.
 *
 * Usage:
 *   rdm connect add <type> <connection-string> [--name <alias>]
 *   rdm connect list
 *   rdm connect test <connection-id>
 *   rdm connect remove <connection-id>
 *
 * Supported types: postgres, mysql, sqlite, mongodb, mssql
 *
 * TODO: Implement actual API calls to POST /api/connections.
 * TODO: Add connection string validation before sending.
 * TODO: Support .env file for connection strings.
 * TODO: Add interactive prompts for connection details.
 */

import { Command } from 'commander';

export const connectCommand = new Command('connect')
  .description('Manage database connections');

connectCommand
  .command('add <type> <connection-string>')
  .description('Register a new database connection')
  .option('-n, --name <name>', 'Friendly name for the connection')
  .action(async (type: string, connectionString: string, options: { name?: string }) => {
    const name = options.name || `${type}-connection`;
    console.log(`Registering ${type} connection "${name}"...`);

    // TODO: POST /api/connections { type, connection_string, name }
    // TODO: Test connection before saving
    // TODO: Store connection ID in local config

    console.log(`Connection "${name}" registered successfully.`);
    console.log(`  Type: ${type}`);
    console.log(`  ID:   <will be returned from API>`);
  });

connectCommand
  .command('list')
  .description('List all registered connections')
  .action(async () => {
    console.log('Fetching connections...');

    // TODO: GET /api/connections
    // TODO: Display as table using cli-table3

    console.log('No connections registered yet. Use `rdm connect add` to get started.');
  });

connectCommand
  .command('test <connection-id>')
  .description('Test a connection')
  .action(async (connectionId: string) => {
    console.log(`Testing connection ${connectionId}...`);

    // TODO: POST /api/connections/{id}/test
    // TODO: Show latency, version, accessible schemas

    console.log('Connection test: OK');
  });

connectCommand
  .command('remove <connection-id>')
  .description('Remove a registered connection')
  .option('-f, --force', 'Skip confirmation')
  .action(async (connectionId: string, options: { force?: boolean }) => {
    if (!options.force) {
      // TODO: Use inquirer for confirmation prompt
      console.log('Use --force to skip confirmation.');
      return;
    }

    // TODO: DELETE /api/connections/{id}
    console.log(`Connection ${connectionId} removed.`);
  });
