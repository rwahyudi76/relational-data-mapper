import type { Metadata } from 'next';
import { RegisterForm } from '@/components/Auth/RegisterForm';

export const metadata: Metadata = {
  title: 'Create account',
};

export default function RegisterPage() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-rdm-bg-dark p-4">
      <RegisterForm />
    </div>
  );
}
