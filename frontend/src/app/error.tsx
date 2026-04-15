'use client';

import { useEffect } from 'react';
import { AlertTriangle, RotateCcw, Home } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import Link from 'next/link';

interface ErrorPageProps {
  error: Error & { digest?: string };
  reset: () => void;
}

export default function ErrorPage({ error, reset }: ErrorPageProps) {
  useEffect(() => {
    console.error('[Global Error]', error);
  }, [error]);

  return (
    <div className="flex min-h-screen items-center justify-center bg-rdm-bg-dark p-4">
      <div className="flex max-w-md flex-col items-center gap-6 text-center">
        <div className="rounded-full bg-rdm-error/10 p-6">
          <AlertTriangle className="h-12 w-12 text-rdm-error" />
        </div>

        <div>
          <h1 className="text-2xl font-bold text-rdm-text-primary">
            Something went wrong
          </h1>
          <p className="mt-2 text-rdm-text-muted">
            An unexpected error occurred. Our team has been notified.
          </p>
          {error.digest && (
            <p className="mt-1 font-mono text-xs text-rdm-text-muted/60">
              Error ID: {error.digest}
            </p>
          )}
        </div>

        <div className="flex gap-3">
          <Button
            variant="outline"
            leftIcon={<RotateCcw className="h-4 w-4" />}
            onClick={reset}
          >
            Try again
          </Button>
          <Link href="/dashboard">
            <Button variant="primary" leftIcon={<Home className="h-4 w-4" />}>
              Go to Dashboard
            </Button>
          </Link>
        </div>
      </div>
    </div>
  );
}
