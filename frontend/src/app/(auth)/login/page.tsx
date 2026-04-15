import type { Metadata } from 'next';
import { LoginForm } from '@/components/Auth/LoginForm';

export const metadata: Metadata = {
  title: 'Sign in',
};

export default function LoginPage() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-rdm-bg-dark p-4">
      <LoginForm />
    </div>
  );
}
