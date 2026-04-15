'use client';

import { Card, CardBody, CardHeader, CardFooter } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { useWorkspaceStore } from '@/stores/workspaceStore';

export default function SettingsPage() {
  const { currentWorkspace } = useWorkspaceStore();

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-rdm-text-primary">Settings</h1>
        <p className="mt-1 text-sm text-rdm-text-muted">
          Manage your workspace settings and preferences.
        </p>
      </div>

      {/* General Settings */}
      <Card>
        <CardHeader>
          <h2 className="text-lg font-semibold text-rdm-text-primary">
            General
          </h2>
        </CardHeader>
        <CardBody className="space-y-4">
          <Input
            label="Workspace Name"
            defaultValue={currentWorkspace?.name || ''}
            placeholder="My Workspace"
          />
          <Input
            label="Description"
            defaultValue={currentWorkspace?.description || ''}
            placeholder="What is this workspace for?"
          />
        </CardBody>
        <CardFooter>
          <Button variant="ghost">Cancel</Button>
          <Button>Save Changes</Button>
        </CardFooter>
      </Card>

      {/* Danger Zone */}
      <Card className="border-rdm-error/30">
        <CardHeader>
          <h2 className="text-lg font-semibold text-rdm-error">Danger Zone</h2>
        </CardHeader>
        <CardBody>
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm font-medium text-rdm-text-primary">
                Delete Workspace
              </p>
              <p className="text-xs text-rdm-text-muted">
                Permanently delete this workspace and all its data. This cannot
                be undone.
              </p>
            </div>
            <Button variant="danger" size="sm">
              Delete
            </Button>
          </div>
        </CardBody>
      </Card>
    </div>
  );
}
