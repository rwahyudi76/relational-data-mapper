'use client';

import { useState, useEffect, type ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { NextIntlClientProvider } from 'next-intl';
import { ToastProvider } from '@/components/Notifications/ToastProvider';
import { ErrorBoundary } from '@/components/ErrorBoundary/ErrorBoundary';
import { installReqTrace } from '@/lib/reqtrace';

interface ProvidersProps {
  children: ReactNode;
  locale: string;
  messages: Record<string, unknown>;
}

export function Providers({ children, locale, messages }: ProvidersProps) {
  // reqtrace: per-page API call tracing + N+1 detection
  useEffect(() => { installReqTrace(); }, []);

  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30 * 1000,
            retry: 2,
            refetchOnWindowFocus: false,
          },
          mutations: {
            retry: 0,
          },
        },
      }),
  );

  return (
    <NextIntlClientProvider locale={locale} messages={messages}>
      <QueryClientProvider client={queryClient}>
        <ErrorBoundary>
          {children}
          <ToastProvider />
        </ErrorBoundary>
      </QueryClientProvider>
    </NextIntlClientProvider>
  );
}
