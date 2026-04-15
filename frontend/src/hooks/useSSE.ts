'use client';

import { useEffect, useRef, useCallback } from 'react';
import { getStoredTokens } from '@/lib/api';

interface UseSSEOptions {
  url: string;
  onMessage: (event: MessageEvent) => void;
  onError?: (event: Event) => void;
  enabled?: boolean;
}

/**
 * Hook for Server-Sent Events with auto-reconnect and auth.
 */
export function useSSE({ url, onMessage, onError, enabled = true }: UseSSEOptions) {
  const eventSourceRef = useRef<EventSource | null>(null);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const retryCount = useRef(0);
  const MAX_RETRIES = 5;

  const connect = useCallback(() => {
    if (!enabled) return;

    const { access } = getStoredTokens();
    const separator = url.includes('?') ? '&' : '?';
    const fullUrl = access ? `${url}${separator}token=${access}` : url;

    const es = new EventSource(fullUrl);
    eventSourceRef.current = es;

    es.onmessage = (event) => {
      retryCount.current = 0;
      onMessage(event);
    };

    es.onerror = (event) => {
      onError?.(event);
      es.close();

      if (retryCount.current < MAX_RETRIES) {
        retryCount.current++;
        const delay = Math.min(1000 * Math.pow(2, retryCount.current), 30000);
        reconnectTimer.current = setTimeout(connect, delay);
      }
    };
  }, [url, onMessage, onError, enabled]);

  const disconnect = useCallback(() => {
    if (reconnectTimer.current) {
      clearTimeout(reconnectTimer.current);
      reconnectTimer.current = null;
    }
    eventSourceRef.current?.close();
    eventSourceRef.current = null;
    retryCount.current = 0;
  }, []);

  useEffect(() => {
    connect();
    return disconnect;
  }, [connect, disconnect]);

  return { disconnect, reconnect: connect };
}
