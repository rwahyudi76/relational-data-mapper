'use client';

import { useState, type FormEvent } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Mail, Lock, User } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Card, CardBody } from '@/components/ui/Card';
import { useAuth } from '@/hooks/useAuth';
import { z } from 'zod';

const registerSchema = z
  .object({
    name: z.string().min(2, 'Name must be at least 2 characters'),
    email: z.string().email('Please enter a valid email address'),
    password: z
      .string()
      .min(8, 'Password must be at least 8 characters')
      .regex(/[A-Z]/, 'Password must contain at least one uppercase letter')
      .regex(/[0-9]/, 'Password must contain at least one number'),
    confirmPassword: z.string(),
  })
  .refine((data) => data.password === data.confirmPassword, {
    message: 'Passwords do not match',
    path: ['confirmPassword'],
  });

export function RegisterForm() {
  const router = useRouter();
  const { register, isLoading, error, clearError } = useAuth({ required: false });
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [validationErrors, setValidationErrors] = useState<Record<string, string>>({});

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    clearError();
    setValidationErrors({});

    const result = registerSchema.safeParse({ name, email, password, confirmPassword });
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
      await register({ name, email, password });
      router.push('/dashboard');
    } catch {
      // Error handled by store
    }
  };

  return (
    <Card className="w-full max-w-md">
      <CardBody>
        <div className="mb-6 text-center">
          <h1 className="text-2xl font-bold text-rdm-text-primary">
            Create account
          </h1>
          <p className="mt-1 text-sm text-rdm-text-muted">
            Get started with RDM
          </p>
        </div>

        {error && (
          <div className="mb-4 rounded-lg border border-rdm-error/30 bg-rdm-error/10 px-4 py-3 text-sm text-rdm-error">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <Input
            label="Name"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            error={validationErrors['name']}
            leftIcon={<User className="h-4 w-4" />}
            placeholder="Your full name"
            autoComplete="name"
          />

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
            placeholder="At least 8 characters"
            hint="Must contain uppercase letter and number"
            autoComplete="new-password"
          />

          <Input
            label="Confirm Password"
            type="password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            error={validationErrors['confirmPassword']}
            leftIcon={<Lock className="h-4 w-4" />}
            placeholder="Re-enter your password"
            autoComplete="new-password"
          />

          <Button
            type="submit"
            className="w-full"
            isLoading={isLoading}
          >
            Create account
          </Button>
        </form>

        <p className="mt-6 text-center text-sm text-rdm-text-muted">
          Already have an account?{' '}
          <Link
            href="/login"
            className="font-medium text-rdm-primary hover:text-blue-400 transition-colors"
          >
            Sign in
          </Link>
        </p>
      </CardBody>
    </Card>
  );
}
