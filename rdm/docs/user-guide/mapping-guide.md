# Mapping Guide

Complete guide to creating, configuring, and managing data mappings in RDM.

## Mapping Concepts

A **mapping** defines how data flows from a source to a target:

- **Source**: Where data comes from (database table, CSV file, API)
- **Target**: Where data goes (database table)
- **Column Mappings**: Which source column maps to which target column
- **Transformations**: How data is modified during transfer
- **Dedup Strategy**: How duplicate records are handled

## Creating a Mapping

### From the Canvas

1. Add source and target nodes to the canvas
2. Drag from a source column handle to a target column handle
3. A mapping edge is created automatically
4. Repeat for each column pair

### From a File

Define mappings in YAML:

```yaml
name: Users to Customers
source:
  connection: my-postgres
  table: users
target:
  connection: my-mysql
  table: customers
columns:
  - source: id
    target: customer_id
  - source: full_name
    target: name
    transform: uppercase
  - source: email
    target: email_address
    transform: trim
  - source: created_at
    target: registration_date
    transform:
      type: format_date
      params:
        format: "%Y-%m-%d"
```

### Auto Mapping

Click **Auto Map** to let the AI suggest mappings based on:
- Column name similarity (fuzzy matching)
- Data type compatibility
- Sample value analysis
- Foreign key relationships

Review suggestions and accept, modify, or reject each one.

## Column Mapping Options

| Option | Description |
|---|---|
| Source Column | Column from source table/file |
| Target Column | Column in target table |
| Transform | Optional transformation to apply |
| Default Value | Value to use when source is NULL |
| Skip if Null | Skip the entire row if this column is NULL |
| Required | Fail the row if this column is NULL |

## Deduplication Strategies

Configure how RDM handles duplicate records:

| Strategy | Behavior |
|---|---|
| **Insert Skip** | Skip row if unique key already exists in target |
| **Insert Update** | Update non-key columns if row exists |
| **Upsert** | Insert or update all columns |
| **Keep Newest** | Keep the row with the latest timestamp |
| **Keep Oldest** | Keep the row with the earliest timestamp |

### Configuring Dedup

1. Click **Dedup Settings** on the mapping
2. Select the unique key columns (e.g., email, or composite id+date)
3. Choose a strategy
4. For timestamp-based strategies, select the timestamp column

## Multi-Table Mappings

Map multiple source tables to multiple target tables in a single mapping:

1. Add multiple source table nodes
2. Add multiple target table nodes
3. Map columns across tables
4. RDM automatically resolves foreign key dependencies
5. Execution inserts in correct order (parent tables first)

## Mapping Versioning

RDM tracks changes to your mappings like Git:

- **Commit**: Save a snapshot with a message
- **History**: View all past versions
- **Diff**: Compare two versions
- **Restore**: Revert to any previous version
- **Branch**: Create experimental variations

## Tips

- Use **Dry Run** to preview results before executing
- Check the **Data Preview** panel to verify sample transformations
- Use **Auto Map** as a starting point, then customize
- Name your mappings descriptively for easy identification
- Commit your mapping after significant changes
