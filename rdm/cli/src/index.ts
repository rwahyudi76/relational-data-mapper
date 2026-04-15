#!/usr/bin/env node
/**
 * rdm-cli — Command-line interface for Relational Data Mapper.
 *
 * Commands:
 *   rdm connect <type> <connection-string>  — Register a database connection
 *   rdm map <source> <target>               — Create or edit a mapping
 *   rdm execute <mapping-id>                — Run an ETL job
 *   rdm status [job-id]                     — Check job status
 *   rdm login                               — Authenticate with RDM server
 *   rdm config                              — View/set configuration
 *
 * TODO: Implement actual API calls to RDM backend.
 * TODO: Add shell completion (bash, zsh, fish).
 * TODO: Add interactive mode for mapping creation.
 */

import { Command } from 'commander';
import { connectCommand } from './commands/connect';
import { mapCommand } from './commands/map';
import { executeCommand } from './commands/execute';
import { statusCommand } from './commands/status';

const program = new Command();

program
  .name('rdm')
  .description('Relational Data Mapper — CLI for ETL operations')
  .version('0.1.0');

// Register subcommands
program.addCommand(connectCommand);
program.addCommand(mapCommand);
program.addCommand(executeCommand);
program.addCommand(statusCommand);

// Global options
program
  .option('--api-url <url>', 'RDM API base URL', 'http://localhost:8000')
  .option('--token <token>', 'Authentication token')
  .option('--format <format>', 'Output format (table, json, csv)', 'table')
  .option('--no-color', 'Disable colored output');

program.parse(process.argv);
