'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useAuthStore } from '@/stores/authStore';
import { getStoredTokens } from '@/lib/api';

/**
 * Hook that gates access to authenticated routes.
 * Redirects to /login if no valid session found.
 * Returns user + auth helpers.
 */
export function useAuth({ required = true }: { required?: boolean } = {}) {
  const router = useRouter();
  const { user, isAuthenticated, isLoading, login, register, logout, fetchUser, clearError, error } =
    useAuthStore();

  useEffect(() => {
    const { access } = getStoredTokens();
    if (access && !user && !isLoading) {
      void fetchUser();
    }
  }, [user, isLoading, fetchUser]);

  useEffect(() => {
    if (required && !isLoading && !isAuthenticated) {
      const { access } = getStoredTokens();
      if (!access) {
        router.replace('/login');
      }
    }
  }, [required, isLoading, isAuthenticated, router]);

  return {
    user,
    isAuthenticated,
    isLoading,
    error,
    login,
    register,
    logout,
    clearError,
  };
}
