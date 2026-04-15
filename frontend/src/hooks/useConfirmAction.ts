'use client';

import { useState, useCallback } from 'react';

interface ConfirmConfig {
  title: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  variant?: 'danger' | 'warning' | 'info';
  /** If set, user must type this exact string to confirm */
  requiredInput?: string;
}

interface ConfirmState extends ConfirmConfig {
  isOpen: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/**
 * Hook for confirming destructive or important actions.
 * Returns a `confirm` function that opens the dialog and
 * resolves when the user confirms or rejects.
 *
 * @example
 * const { confirm, dialogProps } = useConfirmAction();
 * const handleDelete = async () => {
 *   const ok = await confirm({
 *     title: 'Delete workspace',
 *     message: 'This cannot be undone.',
 *     requiredInput: workspace.name,
 *   });
 *   if (ok) deleteWorkspace(workspace.id);
 * };
 */
export function useConfirmAction() {
  const [state, setState] = useState<ConfirmState>({
    isOpen: false,
    title: '',
    message: '',
    onConfirm: () => {},
    onCancel: () => {},
  });

  const confirm = useCallback(
    (config: ConfirmConfig): Promise<boolean> =>
      new Promise((resolve) => {
        setState({
          ...config,
          isOpen: true,
          onConfirm: () => {
            setState((s) => ({ ...s, isOpen: false }));
            resolve(true);
          },
          onCancel: () => {
            setState((s) => ({ ...s, isOpen: false }));
            resolve(false);
          },
        });
      }),
    [],
  );

  return { confirm, dialogProps: state };
}
