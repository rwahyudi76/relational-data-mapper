'use client';

import { useState, useMemo } from 'react';
import { cn } from '@/utils/cn';
import { Modal } from '@/components/ui/Modal';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Badge } from '@/components/ui/Badge';
import { Card, CardBody } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import {
  Search,
  BookTemplate,
  Download,
  Star,
  Clock,
  Users,
  ChevronRight,
  Filter,
} from 'lucide-react';

interface MappingTemplate {
  id: string;
  name: string;
  description: string;
  category: string;
  tags: string[];
  mappingCount: number;
  usageCount: number;
  rating: number;
  author: string;
  created_at: string;
  sourceType: string;
  targetType: string;
}

interface TemplateLibraryProps {
  isOpen: boolean;
  onClose: () => void;
  templates: MappingTemplate[];
  onApplyTemplate: (templateId: string) => void;
  isApplying?: boolean;
}

const categories = [
  'All',
  'CSV Import',
  'Database Migration',
  'API Integration',
  'Data Warehouse',
  'Custom',
];

export function TemplateLibrary({
  isOpen,
  onClose,
  templates,
  onApplyTemplate,
  isApplying = false,
}: TemplateLibraryProps) {
  const [search, setSearch] = useState('');
  const [selectedCategory, setSelectedCategory] = useState('All');
  const [selectedTemplate, setSelectedTemplate] = useState<MappingTemplate | null>(null);
  const [sortBy, setSortBy] = useState<'popular' | 'recent' | 'rating'>('popular');

  const filtered = useMemo(() => {
    let result = [...templates];

    if (selectedCategory !== 'All') {
      result = result.filter((t) => t.category === selectedCategory);
    }

    if (search.trim()) {
      const q = search.toLowerCase();
      result = result.filter(
        (t) =>
          t.name.toLowerCase().includes(q) ||
          t.description.toLowerCase().includes(q) ||
          t.tags.some((tag) => tag.toLowerCase().includes(q)),
      );
    }

    switch (sortBy) {
      case 'popular':
        result.sort((a, b) => b.usageCount - a.usageCount);
        break;
      case 'recent':
        result.sort(
          (a, b) =>
            new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
        );
        break;
      case 'rating':
        result.sort((a, b) => b.rating - a.rating);
        break;
    }

    return result;
  }, [templates, search, selectedCategory, sortBy]);

  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Template Library" size="xl">
      <div className="flex flex-col gap-4" style={{ minHeight: '500px' }}>
        {/* Search and filters */}
        <div className="flex items-center gap-3">
          <div className="flex-1">
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search templates..."
              leftIcon={<Search className="h-4 w-4" />}
            />
          </div>
          <div className="flex items-center gap-1 rounded-lg border border-rdm-bg-light p-1">
            {(['popular', 'recent', 'rating'] as const).map((s) => (
              <button
                key={s}
                className={cn(
                  'rounded-md px-2.5 py-1 text-xs font-medium transition-colors',
                  sortBy === s
                    ? 'bg-rdm-primary/10 text-rdm-primary'
                    : 'text-rdm-text-muted hover:text-rdm-text-primary',
                )}
                onClick={() => setSortBy(s)}
              >
                {s === 'popular' && <Users className="inline h-3 w-3 mr-1" />}
                {s === 'recent' && <Clock className="inline h-3 w-3 mr-1" />}
                {s === 'rating' && <Star className="inline h-3 w-3 mr-1" />}
                {s.charAt(0).toUpperCase() + s.slice(1)}
              </button>
            ))}
          </div>
        </div>

        {/* Category tabs */}
        <div className="flex gap-2 overflow-x-auto pb-1">
          {categories.map((cat) => (
            <button
              key={cat}
              className={cn(
                'whitespace-nowrap rounded-full border px-3 py-1 text-xs font-medium transition-colors',
                selectedCategory === cat
                  ? 'border-rdm-primary bg-rdm-primary/10 text-rdm-primary'
                  : 'border-rdm-bg-light text-rdm-text-muted hover:border-rdm-primary/50 hover:text-rdm-text-primary',
              )}
              onClick={() => setSelectedCategory(cat)}
            >
              {cat}
            </button>
          ))}
        </div>

        {/* Template grid or detail */}
        {selectedTemplate ? (
          <TemplateDetail
            template={selectedTemplate}
            onBack={() => setSelectedTemplate(null)}
            onApply={() => {
              onApplyTemplate(selectedTemplate.id);
              setSelectedTemplate(null);
            }}
            isApplying={isApplying}
          />
        ) : (
          <div className="flex-1 overflow-y-auto">
            {filtered.length === 0 ? (
              <EmptyState
                icon={<BookTemplate className="h-8 w-8" />}
                title="No templates found"
                description="Try adjusting your search or filter criteria."
              />
            ) : (
              <div className="grid grid-cols-2 gap-3">
                {filtered.map((template) => (
                  <TemplateCard
                    key={template.id}
                    template={template}
                    onClick={() => setSelectedTemplate(template)}
                  />
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </Modal>
  );
}

function TemplateCard({
  template,
  onClick,
}: {
  template: MappingTemplate;
  onClick: () => void;
}) {
  return (
    <Card
      className="cursor-pointer transition-all hover:border-rdm-primary/50 hover:shadow-xl"
      onClick={onClick}
    >
      <CardBody className="space-y-2">
        <div className="flex items-start justify-between">
          <div className="flex-1 min-w-0">
            <h4 className="truncate text-sm font-semibold text-rdm-text-primary">
              {template.name}
            </h4>
            <p className="mt-0.5 line-clamp-2 text-xs text-rdm-text-muted">
              {template.description}
            </p>
          </div>
          <ChevronRight className="h-4 w-4 shrink-0 text-rdm-text-muted mt-0.5" />
        </div>

        <div className="flex flex-wrap gap-1">
          {template.tags.slice(0, 3).map((tag) => (
            <Badge key={tag} variant="neutral" size="sm">
              {tag}
            </Badge>
          ))}
        </div>

        <div className="flex items-center gap-3 text-xs text-rdm-text-muted">
          <span className="flex items-center gap-1">
            <Star className="h-3 w-3 text-rdm-warning" />
            {template.rating.toFixed(1)}
          </span>
          <span className="flex items-center gap-1">
            <Download className="h-3 w-3" />
            {template.usageCount}
          </span>
          <span>{template.mappingCount} mappings</span>
        </div>
      </CardBody>
    </Card>
  );
}

function TemplateDetail({
  template,
  onBack,
  onApply,
  isApplying,
}: {
  template: MappingTemplate;
  onBack: () => void;
  onApply: () => void;
  isApplying: boolean;
}) {
  return (
    <div className="flex-1 space-y-4 overflow-y-auto">
      <button
        onClick={onBack}
        className="flex items-center gap-1 text-sm text-rdm-text-muted hover:text-rdm-primary transition-colors"
      >
        <ChevronRight className="h-3.5 w-3.5 rotate-180" />
        Back to templates
      </button>

      <div>
        <h3 className="text-lg font-semibold text-rdm-text-primary">
          {template.name}
        </h3>
        <p className="mt-1 text-sm text-rdm-text-muted">
          {template.description}
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div className="rounded-lg border border-rdm-bg-light px-3 py-2">
          <p className="text-xs text-rdm-text-muted">Source Type</p>
          <p className="text-sm font-medium text-rdm-text-primary">
            {template.sourceType}
          </p>
        </div>
        <div className="rounded-lg border border-rdm-bg-light px-3 py-2">
          <p className="text-xs text-rdm-text-muted">Target Type</p>
          <p className="text-sm font-medium text-rdm-text-primary">
            {template.targetType}
          </p>
        </div>
        <div className="rounded-lg border border-rdm-bg-light px-3 py-2">
          <p className="text-xs text-rdm-text-muted">Mappings</p>
          <p className="text-sm font-medium text-rdm-text-primary">
            {template.mappingCount}
          </p>
        </div>
        <div className="rounded-lg border border-rdm-bg-light px-3 py-2">
          <p className="text-xs text-rdm-text-muted">Used by</p>
          <p className="text-sm font-medium text-rdm-text-primary">
            {template.usageCount} projects
          </p>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {template.tags.map((tag) => (
          <Badge key={tag} variant="info" size="sm">
            {tag}
          </Badge>
        ))}
      </div>

      <div className="flex items-center gap-3 pt-2">
        <Button variant="ghost" onClick={onBack}>
          Cancel
        </Button>
        <Button
          variant="primary"
          onClick={onApply}
          isLoading={isApplying}
          leftIcon={<Download className="h-4 w-4" />}
        >
          Apply Template
        </Button>
      </div>
    </div>
  );
}
