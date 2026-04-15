'use client';

import { useState, useCallback, useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { MappingCanvas } from '@/components/MappingCanvas/MappingCanvas';
import { MappingConfigPanel } from '@/components/MappingConfig/MappingConfigPanel';
import { MappingStats } from '@/components/MappingStats/MappingStats';
import { MappingComments } from '@/components/MappingComments/MappingComments';
import { ColumnSearch } from '@/components/ColumnSearch/ColumnSearch';
import { SQLPreview } from '@/components/SQLPreview/SQLPreview';
import { DataPreview } from '@/components/DataPreview/DataPreview';
import { TemplateLibrary } from '@/components/TemplateLibrary/TemplateLibrary';
import { useMappingStore } from '@/stores/mappingStore';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { Spinner } from '@/components/ui/Spinner';
import { cn } from '@/utils/cn';
import type { SchemaColumn, MappingProject } from '@/types/mapping';
import {
  BarChart3,
  MessageSquare,
  Table2,
  Code2,
  BookTemplate,
  PanelRightClose,
  PanelRightOpen,
} from 'lucide-react';

type SidePanel = 'stats' | 'comments' | 'preview' | 'sql' | null;

export default function MappingCanvasPage() {
  const params = useParams();
  const router = useRouter();
  const projectId = params.id as string;

  const {
    currentProject,
    setProject,
    edges,
    selectedEdgeId,
    setSelectedEdge,
  } = useMappingStore();

  const [sidePanel, setSidePanel] = useState<SidePanel>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [showTemplates, setShowTemplates] = useState(false);

  // Mock data — will be replaced with API calls
  const [sourceColumns] = useState<SchemaColumn[]>([
    { name: 'id', type: 'INTEGER', nullable: false, primary_key: true, foreign_key: null, default_value: null },
    { name: 'first_name', type: 'VARCHAR(100)', nullable: false, primary_key: false, foreign_key: null, default_value: null },
    { name: 'last_name', type: 'VARCHAR(100)', nullable: false, primary_key: false, foreign_key: null, default_value: null },
    { name: 'email', type: 'VARCHAR(255)', nullable: true, primary_key: false, foreign_key: null, default_value: null },
    { name: 'phone', type: 'VARCHAR(20)', nullable: true, primary_key: false, foreign_key: null, default_value: null },
    { name: 'created_date', type: 'DATE', nullable: true, primary_key: false, foreign_key: null, default_value: null },
  ]);

  const [targetColumns] = useState<SchemaColumn[]>([
    { name: 'user_id', type: 'BIGINT', nullable: false, primary_key: true, foreign_key: null, default_value: 'auto_increment' },
    { name: 'full_name', type: 'VARCHAR(200)', nullable: false, primary_key: false, foreign_key: null, default_value: null },
    { name: 'email_address', type: 'VARCHAR(255)', nullable: false, primary_key: false, foreign_key: null, default_value: null },
    { name: 'phone_number', type: 'VARCHAR(20)', nullable: true, primary_key: false, foreign_key: null, default_value: null },
    { name: 'created_at', type: 'TIMESTAMP', nullable: false, primary_key: false, foreign_key: null, default_value: 'CURRENT_TIMESTAMP' },
    { name: 'updated_at', type: 'TIMESTAMP', nullable: false, primary_key: false, foreign_key: null, default_value: 'CURRENT_TIMESTAMP' },
  ]);

  useEffect(() => {
    // Simulate project load
    const timer = setTimeout(() => {
      const mockProject: MappingProject = {
        id: projectId,
        workspace_id: 'ws-1',
        name: 'Contact Import Mapping',
        description: 'Map CSV contacts to users table',
        source_id: 'src-1',
        target_id: 'tgt-1',
        status: 'draft',
        canvas_state: { nodes: [], edges: [], viewport: { x: 0, y: 0, zoom: 1 } },
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      setProject(mockProject);
      setIsLoading(false);
    }, 500);
    return () => clearTimeout(timer);
  }, [projectId, setProject]);

  const handleSave = useCallback(() => {
    // TODO: API call to save canvas state
  }, []);

  const handleRunJob = useCallback(() => {
    router.push(`/jobs/${projectId}-job-${Date.now()}`);
  }, [router, projectId]);

  const handleExportSQL = useCallback(() => {
    setSidePanel('sql');
  }, []);

  const togglePanel = (panel: SidePanel) => {
    setSidePanel((prev) => (prev === panel ? null : panel));
  };

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner size="lg" label="Loading mapping project..." />
      </div>
    );
  }

  return (
    <div className="flex h-[calc(100vh-120px)] flex-col">
      {/* Page header */}
      <div className="flex items-center justify-between px-2 pb-3">
        <div>
          <h1 className="text-xl font-bold text-rdm-text-primary">
            {currentProject?.name || 'Mapping Canvas'}
          </h1>
          <p className="text-sm text-rdm-text-muted">
            {currentProject?.description}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {/* Column search */}
          <ColumnSearch
            sourceColumns={[{ table: 'contacts', columns: sourceColumns }]}
            targetColumns={[{ table: 'users', columns: targetColumns }]}
            onHighlightColumn={() => {}}
            onClearHighlight={() => {}}
            className="w-64"
          />

          {/* Side panel toggles */}
          <div className="flex items-center gap-1 ml-2">
            <Button
              variant={sidePanel === 'stats' ? 'primary' : 'ghost'}
              size="sm"
              onClick={() => togglePanel('stats')}
            >
              <BarChart3 className="h-4 w-4" />
            </Button>
            <Button
              variant={sidePanel === 'preview' ? 'primary' : 'ghost'}
              size="sm"
              onClick={() => togglePanel('preview')}
            >
              <Table2 className="h-4 w-4" />
            </Button>
            <Button
              variant={sidePanel === 'sql' ? 'primary' : 'ghost'}
              size="sm"
              onClick={() => togglePanel('sql')}
            >
              <Code2 className="h-4 w-4" />
            </Button>
            <Button
              variant={sidePanel === 'comments' ? 'primary' : 'ghost'}
              size="sm"
              onClick={() => togglePanel('comments')}
            >
              <MessageSquare className="h-4 w-4" />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setShowTemplates(true)}
            >
              <BookTemplate className="h-4 w-4" />
            </Button>
          </div>
        </div>
      </div>

      {/* Main content area */}
      <div className="flex flex-1 overflow-hidden rounded-xl border border-rdm-bg-light">
        {/* Canvas */}
        <div className="flex-1">
          <MappingCanvas
            projectId={projectId}
            sourceColumns={sourceColumns}
            targetColumns={targetColumns}
            onSave={handleSave}
            onRunJob={handleRunJob}
            onExportSQL={handleExportSQL}
          />
        </div>

        {/* Side panel */}
        {sidePanel && (
          <div className="w-[400px] border-l border-rdm-bg-light bg-rdm-bg-surface overflow-y-auto">
            {sidePanel === 'stats' && (
              <div className="p-4">
                <MappingStats
                  sourceColumns={sourceColumns}
                  targetColumns={targetColumns}
                  edges={edges}
                />
              </div>
            )}
            {sidePanel === 'comments' && (
              <MappingComments
                edgeId={selectedEdgeId || 'general'}
                comments={[]}
                currentUserId="user-1"
                onAddComment={() => {}}
                onEditComment={() => {}}
                onDeleteComment={() => {}}
              />
            )}
            {sidePanel === 'preview' && (
              <div className="p-4">
                <DataPreview
                  columns={sourceColumns.map((c) => ({
                    name: c.name,
                    type: c.type,
                  }))}
                  rows={[]}
                  totalRows={0}
                  page={1}
                  perPage={25}
                  onPageChange={() => {}}
                />
              </div>
            )}
            {sidePanel === 'sql' && (
              <div className="p-4">
                <SQLPreview
                  sql={`-- Generated SQL for mapping: ${currentProject?.name || 'Untitled'}\n-- Target: users table\n\nINSERT INTO users (full_name, email_address, phone_number, created_at, updated_at)\nSELECT\n  CONCAT(first_name, ' ', last_name) AS full_name,\n  email AS email_address,\n  phone AS phone_number,\n  created_date AS created_at,\n  CURRENT_TIMESTAMP AS updated_at\nFROM source_contacts;`}
                  dialect="postgresql"
                />
              </div>
            )}
          </div>
        )}

        {/* Config panel (for selected edge) */}
        {selectedEdgeId && !sidePanel && (
          <MappingConfigPanel
            edgeId={selectedEdgeId}
            onClose={() => setSelectedEdge(null)}
          />
        )}
      </div>

      {/* Template library modal */}
      <TemplateLibrary
        isOpen={showTemplates}
        onClose={() => setShowTemplates(false)}
        templates={[]}
        onApplyTemplate={() => {}}
      />
    </div>
  );
}
