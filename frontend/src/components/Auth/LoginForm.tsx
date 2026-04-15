'use client';

import { useState, type FormEvent } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Mail, Lock } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Card, CardBody } from '@/components/ui/Card';
import { useAuth } from '@/hooks/useAuth';
import { z } from 'zod';

const loginSchema = z.object({
  email: z.string().email('Please enter a valid email address'),
  password: z.string().min(1, 'Password is required'),
});

export function LoginForm() {
  const router = useRouter();
  const { login, isLoading, error, clearError } = useAuth({ required: false });
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [validationErrors, setValidationErrors] = useState<Record<string, string>>({});

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    clearError();
    setValidationErrors({});

    const result = loginSchema.safeParse({ email, password });
    if (!result.success) {
      const errors: Record<string, string> = {};
      result.error.issues.forEach((issue) => {
        const key = issue.path[0];
        if (typeof key === 'string') {
          errors[key] = issue.message;
        }
      });
      setValidationErrors(errors);
      return;
    }

    try {
      await login({ email, password });
      router.push('/dashboard');
    } catch {
      // Error is handled by the store
    }
  };

  return (
    <Card className="w-full max-w-md">
      <CardBody>
        <div className="mb-6 text-center">
          <h1 className="text-2xl font-bold text-rdm-text-primary">
            Welcome back
          </h1>
          <p className="mt-1 text-sm text-rdm-text-muted">
            Sign in to your RDM account
          </p>
        </div>

        {error && (
          <div className="mb-4 rounded-lg border border-rdm-error/30 bg-rdm-error/10 px-4 py-3 text-sm text-rdm-error">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <Input
            label="Email"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            error={validationErrors['email']}
            leftIcon={<Mail className="h-4 w-4" />}
            placeholder="you@example.com"
            autoComplete="email"
          />

          <Input
            label="Password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={validationErrors['password']}
            leftIcon={<Lock className="h-4 w-4" />}
            placeholder="Enter your password"
            autoComplete="current-password"
          />

          <Button
            type="submit"
            className="w-full"
            isLoading={isLoading}
          >
            Sign in
          </Button>
        </form>

        <p className="mt-6 text-center text-sm text-rdm-text-muted">
          Don&apos;t have an account?{' '}
          <Link
            href="/register"
            className="font-medium text-rdm-primary hover:text-blue-400 transition-colors"
          >
            Sign up
          </Link>
        </p>
      </CardBody>
    </Card>
  );
}
