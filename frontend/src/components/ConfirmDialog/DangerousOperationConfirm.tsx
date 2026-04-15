'use client';

import { useState } from 'react';
import { Modal } from '@/components/ui/Modal';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { cn } from '@/utils/cn';
import { ShieldAlert, AlertTriangle } from 'lucide-react';

interface DangerousOperationConfirmProps {
  isOpen: boolean;
  title: string;
  message: string;
  /** The exact workspace name the user must type to confirm */
  workspaceName: string;
  /** Additional warning text shown below the main message */
  consequences?: string[];
  confirmLabel?: string;
  onConfirm: () => void;
  onCancel: () => void;
  isConfirming?: boolean;
}

export function DangerousOperationConfirm({
  isOpen,
  title,
  message,
  workspaceName,
  consequences = [],
  confirmLabel = 'I understand, delete permanently',
  onConfirm,
  onCancel,
  isConfirming = false,
}: DangerousOperationConfirmProps) {
  const [inputValue, setInputValue] = useState('');
  const canConfirm = inputValue === workspaceName;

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
      <div className="flex flex-col gap-5 py-2">
        {/* Icon */}
        <div className="flex justify-center">
          <div className="rounded-full bg-rdm-error/10 p-4">
            <ShieldAlert className="h-8 w-8 text-rdm-error" />
          </div>
        </div>

        {/* Title and message */}
        <div className="text-center">
          <h3 className="text-lg font-bold text-rdm-text-primary">{title}</h3>
          <p className="mt-2 text-sm text-rdm-text-muted">{message}</p>
        </div>

        {/* Consequences warning */}
        {consequences.length > 0 && (
          <div className="rounded-lg border border-rdm-error/30 bg-rdm-error/5 p-4">
            <div className="flex items-center gap-2 mb-2">
              <AlertTriangle className="h-4 w-4 text-rdm-error" />
              <span className="text-sm font-semibold text-rdm-error">
                This action will:
              </span>
            </div>
            <ul className="space-y-1.5">
              {consequences.map((c, idx) => (
                <li
                  key={idx}
                  className="flex items-start gap-2 text-sm text-rdm-text-muted"
                >
                  <span className="mt-0.5 h-1.5 w-1.5 shrink-0 rounded-full bg-rdm-error" />
                  {c}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Confirmation input */}
        <div>
          <p className="mb-2 text-sm text-rdm-text-muted">
            Type the workspace name{' '}
            <code className="rounded bg-rdm-bg-light px-1.5 py-0.5 font-mono text-sm font-semibold text-rdm-error">
              {workspaceName}
            </code>{' '}
            to confirm:
          </p>
          <Input
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            placeholder={workspaceName}
            autoFocus
            error={
              inputValue.length > 0 && !canConfirm
                ? 'Name does not match'
                : undefined
            }
          />
        </div>

        {/* Actions */}
        <div className="flex gap-3">
          <Button
            variant="ghost"
            className="flex-1"
            onClick={handleCancel}
            disabled={isConfirming}
          >
            Cancel
          </Button>
          <Button
            variant="danger"
            className="flex-1"
            onClick={handleConfirm}
            disabled={!canConfirm}
            isLoading={isConfirming}
          >
            {confirmLabel}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
