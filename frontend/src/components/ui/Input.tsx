'use client';

import { forwardRef, type InputHTMLAttributes, useState } from 'react';
import { cn } from '@/utils/cn';
import { Eye, EyeOff } from 'lucide-react';

interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  error?: string;
  hint?: string;
  leftIcon?: React.ReactNode;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(
  ({ label, error, hint, leftIcon, className, type, id, ...props }, ref) => {
    const [showPassword, setShowPassword] = useState(false);
    const isPassword = type === 'password';
    const inputId = id || label?.toLowerCase().replace(/\s+/g, '-');

    return (
      <div className="flex flex-col gap-1.5">
        {label && (
          <label
            htmlFor={inputId}
            className="text-sm font-medium text-rdm-text-primary"
          >
            {label}
          </label>
        )}
        <div className="relative">
          {leftIcon && (
            <div className="absolute left-3 top-1/2 -translate-y-1/2 text-rdm-text-muted">
              {leftIcon}
            </div>
          )}
          <input
            ref={ref}
            id={inputId}
            type={isPassword && showPassword ? 'text' : type}
            className={cn(
              'w-full rounded-lg border bg-rdm-bg-surface px-3 py-2.5 text-sm text-rdm-text-primary',
              'placeholder:text-rdm-text-muted/60',
              'transition-colors focus:outline-none focus:ring-2 focus:ring-offset-1 focus:ring-offset-rdm-bg-dark',
              error
                ? 'border-rdm-error focus:ring-rdm-error/50'
                : 'border-rdm-bg-light focus:border-rdm-primary focus:ring-rdm-primary/50',
              leftIcon && 'pl-10',
              isPassword && 'pr-10',
              className,
            )}
            {...props}
          />
          {isPassword && (
            <button
              type="button"
              onClick={() => setShowPassword(!showPassword)}
              className="absolute right-3 top-1/2 -translate-y-1/2 text-rdm-text-muted hover:text-rdm-text-primary"
              tabIndex={-1}
            >
              {showPassword ? (
                <EyeOff className="h-4 w-4" />
              ) : (
                <Eye className="h-4 w-4" />
              )}
            </button>
          )}
        </div>
        {error && <p className="text-xs text-rdm-error">{error}</p>}
        {hint && !error && (
          <p className="text-xs text-rdm-text-muted">{hint}</p>
        )}
      </div>
    );
  },
);

Input.displayName = 'Input';
