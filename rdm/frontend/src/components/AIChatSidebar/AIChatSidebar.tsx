/**
 * AIChatSidebar — AI assistant chat panel for mapping guidance.
 *
 * Provides a conversational interface where users can ask the AI assistant
 * for help with mapping configuration, transformations, and troubleshooting.
 *
 * Features:
 *   - Chat message thread with user/assistant bubbles
 *   - Context-aware suggestions based on current mapping
 *   - Quick action buttons (suggest mapping, fix errors, explain transform)
 *   - Streaming response display
 *   - Message history persistence
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';

// ── Types ─────────────────────────────────────────────────────────────────────

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  timestamp: string;
  isStreaming?: boolean;
  actions?: SuggestedAction[];
}

interface SuggestedAction {
  label: string;
  type: 'apply_mapping' | 'add_transform' | 'fix_error' | 'explain';
  payload: Record<string, unknown>;
}

interface MappingContext {
  mappingId?: string;
  sourceTable?: string;
  targetTable?: string;
  selectedColumns?: string[];
  lastError?: string;
}

interface AIChatSidebarProps {
  isOpen: boolean;
  onClose: () => void;
  context: MappingContext;
  onApplyAction?: (action: SuggestedAction) => void;
  className?: string;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function generateId(): string {
  return `msg-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

const QUICK_PROMPTS = [
  { label: 'Suggest mappings', prompt: 'Suggest the best column mappings for my source and target tables.' },
  { label: 'Fix errors', prompt: 'Help me fix the errors in my current mapping execution.' },
  { label: 'Explain transform', prompt: 'Explain what transformations I should apply to my data.' },
  { label: 'Optimize performance', prompt: 'How can I optimize this ETL job for better performance?' },
];

// ── Component ─────────────────────────────────────────────────────────────────

export const AIChatSidebar: React.FC<AIChatSidebarProps> = ({
  isOpen,
  onClose,
  context,
  onApplyAction,
  className = '',
}) => {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: 'welcome',
      role: 'assistant',
      content: 'Hi! I can help you with mapping configuration, transformations, and troubleshooting. What do you need?',
      timestamp: new Date().toISOString(),
    },
  ]);
  const [inputValue, setInputValue] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  // Auto-scroll to bottom
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // Focus input when sidebar opens
  useEffect(() => {
    if (isOpen) inputRef.current?.focus();
  }, [isOpen]);

  const sendMessage = useCallback(
    async (content: string) => {
      if (!content.trim() || isLoading) return;

      const userMsg: ChatMessage = {
        id: generateId(),
        role: 'user',
        content: content.trim(),
        timestamp: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, userMsg]);
      setInputValue('');
      setIsLoading(true);

      /**
       * TODO: Send message to backend /api/ai/chat endpoint.
       * TODO: Include mapping context (source/target tables, selected columns).
       * TODO: Implement streaming response via SSE or WebSocket.
       * TODO: Parse action suggestions from AI response.
       * TODO: Persist chat history per mapping session.
       */

      // Placeholder response
      const assistantMsg: ChatMessage = {
        id: generateId(),
        role: 'assistant',
        content: `I understand you need help with: "${content.trim()}". Let me analyze your mapping context...

This is a placeholder response. In production, this would call the AI backend service with your current mapping context (${context.sourceTable ?? 'no source'} -> ${context.targetTable ?? 'no target'}) to provide intelligent suggestions.`,
        timestamp: new Date().toISOString(),
        actions: [
          {
            label: 'Apply suggested mapping',
            type: 'apply_mapping',
            payload: { suggestion: 'auto' },
          },
        ],
      };

      // Simulate streaming delay
      setTimeout(() => {
        setMessages((prev) => [...prev, assistantMsg]);
        setIsLoading(false);
      }, 800);
    },
    [isLoading, context],
  );

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage(inputValue);
    }
  };

  if (!isOpen) return null;

  return (
    <div
      className={`ai-chat-sidebar fixed right-0 top-0 h-full w-96 bg-white shadow-xl border-l flex flex-col z-50 ${className}`}
    >
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3 border-b bg-gradient-to-r from-blue-50 to-purple-50">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 bg-blue-500 rounded-lg flex items-center justify-center text-white text-sm font-bold">
            AI
          </div>
          <div>
            <h3 className="text-sm font-semibold text-gray-900">RDM Assistant</h3>
            <p className="text-xs text-gray-500">Mapping & transformation help</p>
          </div>
        </div>
        <button
          onClick={onClose}
          className="p-1.5 text-gray-400 hover:text-gray-600 rounded"
        >
          X
        </button>
      </div>

      {/* Quick prompts */}
      <div className="flex gap-2 px-4 py-2 border-b overflow-x-auto">
        {QUICK_PROMPTS.map((qp) => (
          <button
            key={qp.label}
            onClick={() => sendMessage(qp.prompt)}
            className="px-2.5 py-1 text-xs bg-gray-100 text-gray-600 rounded-full whitespace-nowrap hover:bg-gray-200"
          >
            {qp.label}
          </button>
        ))}
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto px-4 py-3 space-y-3">
        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
          >
            <div
              className={`max-w-[85%] rounded-lg px-3 py-2 text-sm ${
                msg.role === 'user'
                  ? 'bg-blue-500 text-white'
                  : 'bg-gray-100 text-gray-800'
              }`}
            >
              <div className="whitespace-pre-wrap">{msg.content}</div>

              {/* Action buttons */}
              {msg.actions && msg.actions.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {msg.actions.map((action, idx) => (
                    <button
                      key={idx}
                      onClick={() => onApplyAction?.(action)}
                      className="px-2 py-1 text-xs bg-blue-50 text-blue-700 rounded border border-blue-200 hover:bg-blue-100"
                    >
                      {action.label}
                    </button>
                  ))}
                </div>
              )}

              <div className="text-[10px] mt-1 opacity-50">
                {new Date(msg.timestamp).toLocaleTimeString()}
              </div>
            </div>
          </div>
        ))}

        {isLoading && (
          <div className="flex justify-start">
            <div className="bg-gray-100 rounded-lg px-3 py-2 text-sm text-gray-500">
              Thinking...
            </div>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Input */}
      <div className="border-t px-4 py-3">
        <div className="flex items-center gap-2">
          <input
            ref={inputRef}
            type="text"
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask about mappings, transforms, errors..."
            className="flex-1 px-3 py-2 text-sm border rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-300"
            disabled={isLoading}
          />
          <button
            onClick={() => sendMessage(inputValue)}
            disabled={isLoading || !inputValue.trim()}
            className="px-3 py-2 bg-blue-500 text-white text-sm rounded-lg hover:bg-blue-600 disabled:opacity-50"
          >
            Send
          </button>
        </div>
      </div>
    </div>
  );
};

export default AIChatSidebar;
