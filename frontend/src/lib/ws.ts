import { getStoredTokens } from './api';

type MessageHandler = (data: unknown) => void;

interface WSOptions {
  reconnect?: boolean;
  maxRetries?: number;
  retryDelay?: number;
}

const DEFAULT_OPTIONS: Required<WSOptions> = {
  reconnect: true,
  maxRetries: 5,
  retryDelay: 3000,
};

class WebSocketClient {
  private ws: WebSocket | null = null;
  private url: string;
  private options: Required<WSOptions>;
  private handlers = new Map<string, Set<MessageHandler>>();
  private retryCount = 0;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private intentionalClose = false;

  constructor(url: string, options?: WSOptions) {
    this.url = url;
    this.options = { ...DEFAULT_OPTIONS, ...options };
  }

  connect(): void {
    if (this.ws?.readyState === WebSocket.OPEN) return;

    const { access } = getStoredTokens();
    const wsUrl = access ? `${this.url}?token=${access}` : this.url;

    this.ws = new WebSocket(wsUrl);
    this.intentionalClose = false;

    this.ws.onopen = () => {
      this.retryCount = 0;
      this.emit('_connected', null);
    };

    this.ws.onmessage = (event: MessageEvent) => {
      try {
        const parsed = JSON.parse(event.data as string) as {
          type: string;
          payload: unknown;
        };
        this.emit(parsed.type, parsed.payload);
        this.emit('_message', parsed);
      } catch {
        this.emit('_raw', event.data);
      }
    };

    this.ws.onclose = () => {
      this.emit('_disconnected', null);
      if (
        !this.intentionalClose &&
        this.options.reconnect &&
        this.retryCount < this.options.maxRetries
      ) {
        this.retryCount++;
        const delay = this.options.retryDelay * Math.pow(2, this.retryCount - 1);
        this.reconnectTimer = setTimeout(() => this.connect(), delay);
      }
    };

    this.ws.onerror = (error) => {
      this.emit('_error', error);
    };
  }

  disconnect(): void {
    this.intentionalClose = true;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.ws?.close();
    this.ws = null;
  }

  send(type: string, payload: unknown): void {
    if (this.ws?.readyState !== WebSocket.OPEN) {
      console.warn('[WS] Cannot send, connection not open');
      return;
    }
    this.ws.send(JSON.stringify({ type, payload }));
  }

  on(event: string, handler: MessageHandler): () => void {
    if (!this.handlers.has(event)) {
      this.handlers.set(event, new Set());
    }
    this.handlers.get(event)!.add(handler);

    return () => {
      this.handlers.get(event)?.delete(handler);
    };
  }

  private emit(event: string, data: unknown): void {
    this.handlers.get(event)?.forEach((handler) => handler(data));
  }

  get isConnected(): boolean {
    return this.ws?.readyState === WebSocket.OPEN;
  }
}

let wsInstance: WebSocketClient | null = null;

export function getWSClient(): WebSocketClient {
  if (!wsInstance) {
    const wsUrl = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8000/ws';
    wsInstance = new WebSocketClient(wsUrl);
  }
  return wsInstance;
}

export { WebSocketClient };
export default WebSocketClient;
