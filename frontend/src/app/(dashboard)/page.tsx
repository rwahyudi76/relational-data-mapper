'use client';

import { Database, GitBranch, Play, TrendingUp } from 'lucide-react';
import { Card, CardBody, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';

interface StatCardProps {
  title: string;
  value: string;
  change?: string;
  icon: React.ReactNode;
}

function StatCard({ title, value, change, icon }: StatCardProps) {
  return (
    <Card>
      <CardBody className="flex items-center gap-4">
        <div className="rounded-lg bg-rdm-primary/10 p-3 text-rdm-primary">
          {icon}
        </div>
        <div className="flex-1">
          <p className="text-sm text-rdm-text-muted">{title}</p>
          <p className="text-2xl font-bold text-rdm-text-primary">{value}</p>
        </div>
        {change && (
          <Badge variant="success" size="sm">
            {change}
          </Badge>
        )}
      </CardBody>
    </Card>
  );
}

export default function DashboardPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-rdm-text-primary">Dashboard</h1>
        <p className="mt-1 text-sm text-rdm-text-muted">
          Overview of your data mapping workspace.
        </p>
      </div>

      {/* Stats Grid */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          title="Data Sources"
          value="0"
          icon={<Database className="h-6 w-6" />}
        />
        <StatCard
          title="Active Mappings"
          value="0"
          icon={<GitBranch className="h-6 w-6" />}
        />
        <StatCard
          title="Jobs Run"
          value="0"
          icon={<Play className="h-6 w-6" />}
        />
        <StatCard
          title="Success Rate"
          value="--"
          icon={<TrendingUp className="h-6 w-6" />}
        />
      </div>

      {/* Recent Activity */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <h2 className="text-lg font-semibold text-rdm-text-primary">
              Recent Mappings
            </h2>
          </CardHeader>
          <CardBody>
            <div className="py-8 text-center text-sm text-rdm-text-muted">
              No mappings yet. Create one to get started.
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader>
            <h2 className="text-lg font-semibold text-rdm-text-primary">
              Recent Jobs
            </h2>
          </CardHeader>
          <CardBody>
            <div className="py-8 text-center text-sm text-rdm-text-muted">
              No jobs yet. Run a mapping to see results here.
            </div>
          </CardBody>
        </Card>
      </div>
    </div>
  );
}
