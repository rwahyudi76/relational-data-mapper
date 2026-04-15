'use client';

import { useState } from 'react';
import { Modal } from './Modal';
import { Button } from './Button';
import { Input } from './Input';
import { AlertTriangle, Info, ShieldAlert } from 'lucide-react';
import { cn } from '@/utils/cn';

interface ConfirmDialogProps {
  isOpen: boolean;
  title: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  variant?: 'danger' | 'warning' | 'info';
  /** If set, user must type this exact value to enable the confirm button */
  requiredInput?: string;
  onConfirm: () => void;
  onCancel: () => void;
}

const variantConfig = {
  danger: {
    icon: ShieldAlert,
    iconColor: 'text-rdm-error',
    iconBg: 'bg-rdm-error/10',
    buttonVariant: 'danger' as const,
  },
  warning: {
    icon: AlertTriangle,
    iconColor: 'text-rdm-warning',
    iconBg: 'bg-rdm-warning/10',
    buttonVariant: 'primary' as const,
  },
  info: {
    icon: Info,
    iconColor: 'text-rdm-primary',
    iconBg: 'bg-rdm-primary/10',
    buttonVariant: 'primary' as const,
  },
};

export function ConfirmDialog({
  isOpen,
  title,
  message,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  variant = 'danger',
  requiredInput,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const [inputValue, setInputValue] = useState('');
  const config = variantConfig[variant];
  const Icon = config.icon;

  const canConfirm = requiredInput ? inputValue === requiredInput : true;

  const handleConfirm = () => {
    if (canConfirm) {
      setInputValue('');
      onConfirm();
    }
  };

  const handleCancel = () => {
    setInputValue('');
    onCancel();
  };

  return (
    <Modal isOpen={isOpen} onClose={handleCancel} size="sm" persistent>
      <div className="flex flex-col items-center gap-4 py-2">
        <div className={cn('rounded-full p-3', config.iconBg)}>
          <Icon className={cn('h-6 w-6', config.iconColor)} />
        </div>

        <div className="text-center">
          <h3 className="text-lg font-semibold text-rdm-text-primary">
            {title}
          </h3>
          <p className="mt-1 text-sm text-rdm-text-muted">{message}</p>
        </div>

        {requiredInput && (
          <div className="w-full">
            <p className="mb-2 text-sm text-rdm-text-muted">
              Type{' '}
              <code className="rounded bg-rdm-bg-light px-1.5 py-0.5 font-mono text-rdm-text-primary">
                {requiredInput}
              </code>{' '}
              to confirm:
            </p>
            <Input
              value={inputValue}
              onChange={(e) => setInputValue(e.target.value)}
              placeholder={requiredInput}
              autoFocus
            />
          </div>
        )}

        <div className="flex w-full gap-3 pt-2">
          <Button
            variant="ghost"
            className="flex-1"
            onClick={handleCancel}
          >
            {cancelLabel}
          </Button>
          <Button
            variant={config.buttonVariant}
            className="flex-1"
            onClick={handleConfirm}
            disabled={!canConfirm}
          >
            {confirmLabel}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
