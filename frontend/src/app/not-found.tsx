import Link from 'next/link';
import { FileQuestion, Home } from 'lucide-react';
import { Button } from '@/components/ui/Button';

export default function NotFoundPage() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-rdm-bg-dark p-4">
      <div className="flex max-w-md flex-col items-center gap-6 text-center">
        <div className="rounded-full bg-rdm-primary/10 p-6">
          <FileQuestion className="h-12 w-12 text-rdm-primary" />
        </div>

        <div>
          <h1 className="text-4xl font-bold text-rdm-text-primary">404</h1>
          <h2 className="mt-2 text-xl font-semibold text-rdm-text-primary">
            Page not found
          </h2>
          <p className="mt-2 text-rdm-text-muted">
            The page you&apos;re looking for doesn&apos;t exist or has been moved.
          </p>
        </div>

        <Link href="/dashboard">
          <Button variant="primary" leftIcon={<Home className="h-4 w-4" />}>
            Back to Dashboard
          </Button>
        </Link>
      </div>
    </div>
  );
}
