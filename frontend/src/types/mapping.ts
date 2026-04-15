export interface DataSource {
  id: string;
  workspace_id: string;
  name: string;
  type: DataSourceType;
  config: DataSourceConfig;
  status: ConnectionStatus;
  created_at: string;
  updated_at: string;
}

export type DataSourceType = 'postgresql' | 'mysql' | 'mongodb' | 'csv' | 'json' | 'api';

export type ConnectionStatus = 'connected' | 'disconnected' | 'error' | 'testing';

export interface DataSourceConfig {
  host?: string;
  port?: number;
  database?: string;
  username?: string;
  ssl?: boolean;
  url?: string;
  file_path?: string;
}

export interface SchemaTable {
  name: string;
  schema: string;
  columns: SchemaColumn[];
}

export interface SchemaColumn {
  name: string;
  type: string;
  nullable: boolean;
  primary_key: boolean;
  foreign_key: ForeignKeyRef | null;
  default_value: string | null;
}

export interface ForeignKeyRef {
  table: string;
  column: string;
}

export interface MappingProject {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  source_id: string;
  target_id: string;
  status: MappingStatus;
  canvas_state: CanvasState;
  created_at: string;
  updated_at: string;
}

export type MappingStatus = 'draft' | 'active' | 'paused' | 'archived';

export interface CanvasState {
  nodes: CanvasNode[];
  edges: CanvasEdge[];
  viewport: { x: number; y: number; zoom: number };
}

export interface CanvasNode {
  id: string;
  type: 'source_table' | 'target_table' | 'transform';
  position: { x: number; y: number };
  data: {
    table?: SchemaTable;
    transform_type?: TransformType;
    config?: Record<string, unknown>;
  };
}

export interface CanvasEdge {
  id: string;
  source: string;
  target: string;
  source_handle: string;
  target_handle: string;
  data?: {
    transform?: TransformType;
    expression?: string;
  };
}

export type TransformType =
  | 'direct'
  | 'concatenate'
  | 'split'
  | 'lookup'
  | 'calculate'
  | 'format'
  | 'conditional'
  | 'aggregate'
  | 'custom_sql';

export interface FieldMapping {
  id: string;
  mapping_project_id: string;
  source_table: string;
  source_column: string;
  target_table: string;
  target_column: string;
  transform: TransformType;
  expression: string | null;
  is_active: boolean;
}
