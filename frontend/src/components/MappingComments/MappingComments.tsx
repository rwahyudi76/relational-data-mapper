'use client';

import { useState, useRef, useEffect } from 'react';
import { cn } from '@/utils/cn';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { formatDistanceToNow } from 'date-fns';
import {
  MessageSquare,
  Send,
  MoreHorizontal,
  Trash2,
  Edit3,
  Reply,
  X,
} from 'lucide-react';

interface Comment {
  id: string;
  author: {
    id: string;
    name: string;
    avatar_url: string | null;
  };
  content: string;
  created_at: string;
  updated_at: string;
  parent_id: string | null;
  replies?: Comment[];
}

interface MappingCommentsProps {
  edgeId: string;
  comments: Comment[];
  currentUserId: string;
  onAddComment: (content: string, parentId?: string) => void;
  onEditComment: (commentId: string, content: string) => void;
  onDeleteComment: (commentId: string) => void;
  isLoading?: boolean;
  className?: string;
}

export function MappingComments({
  edgeId,
  comments,
  currentUserId,
  onAddComment,
  onEditComment,
  onDeleteComment,
  isLoading = false,
  className,
}: MappingCommentsProps) {
  const [newComment, setNewComment] = useState('');
  const [replyingTo, setReplyingTo] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editContent, setEditContent] = useState('');
  const [openMenu, setOpenMenu] = useState<string | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [comments.length]);

  const handleSubmit = () => {
    const content = newComment.trim();
    if (!content) return;
    onAddComment(content, replyingTo || undefined);
    setNewComment('');
    setReplyingTo(null);
  };

  const handleEdit = (commentId: string) => {
    const content = editContent.trim();
    if (!content) return;
    onEditComment(commentId, content);
    setEditingId(null);
    setEditContent('');
  };

  const handleKeyDown = (e: React.KeyboardEvent, action: () => void) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      action();
    }
  };

  const topLevel = comments.filter((c) => !c.parent_id);

  return (
    <div className={cn('flex flex-col h-full', className)}>
      {/* Header */}
      <div className="flex items-center gap-2 border-b border-rdm-bg-light px-4 py-3">
        <MessageSquare className="h-4 w-4 text-rdm-primary" />
        <h3 className="text-sm font-semibold text-rdm-text-primary">
          Comments
        </h3>
        <Badge variant="neutral" size="sm">
          {comments.length}
        </Badge>
      </div>

      {/* Comment thread */}
      <div className="flex-1 overflow-y-auto px-4 py-3 space-y-4">
        {topLevel.length === 0 && !isLoading && (
          <p className="text-center text-sm text-rdm-text-muted py-8">
            No comments yet. Start the conversation.
          </p>
        )}

        {topLevel.map((comment) => (
          <CommentItem
            key={comment.id}
            comment={comment}
            currentUserId={currentUserId}
            editingId={editingId}
            editContent={editContent}
            openMenu={openMenu}
            onSetEditContent={setEditContent}
            onStartEdit={(id, content) => {
              setEditingId(id);
              setEditContent(content);
            }}
            onCancelEdit={() => {
              setEditingId(null);
              setEditContent('');
            }}
            onSaveEdit={handleEdit}
            onDelete={onDeleteComment}
            onReply={(id) => {
              setReplyingTo(id);
              inputRef.current?.focus();
            }}
            onToggleMenu={(id) =>
              setOpenMenu(openMenu === id ? null : id)
            }
          />
        ))}
        <div ref={endRef} />
      </div>

      {/* Reply banner */}
      {replyingTo && (
        <div className="flex items-center gap-2 border-t border-rdm-bg-light bg-rdm-primary/5 px-4 py-2">
          <Reply className="h-3.5 w-3.5 text-rdm-primary" />
          <span className="text-xs text-rdm-text-muted">
            Replying to{' '}
            <span className="font-medium text-rdm-text-primary">
              {comments.find((c) => c.id === replyingTo)?.author.name}
            </span>
          </span>
          <button
            onClick={() => setReplyingTo(null)}
            className="ml-auto text-rdm-text-muted hover:text-rdm-text-primary"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Input */}
      <div className="border-t border-rdm-bg-light px-4 py-3">
        <div className="flex gap-2">
          <textarea
            ref={inputRef}
            value={newComment}
            onChange={(e) => setNewComment(e.target.value)}
            onKeyDown={(e) => handleKeyDown(e, handleSubmit)}
            placeholder="Add a comment... (Cmd+Enter to send)"
            rows={2}
            className={cn(
              'flex-1 resize-none rounded-lg border border-rdm-bg-light bg-rdm-bg-dark px-3 py-2 text-sm text-rdm-text-primary',
              'placeholder:text-rdm-text-muted/60 focus:border-rdm-primary focus:outline-none focus:ring-2 focus:ring-rdm-primary/50',
            )}
          />
          <Button
            variant="primary"
            size="sm"
            onClick={handleSubmit}
            disabled={!newComment.trim() || isLoading}
            className="self-end"
          >
            <Send className="h-4 w-4" />
          </Button>
        </div>
      </div>
    </div>
  );
}

function CommentItem({
  comment,
  currentUserId,
  editingId,
  editContent,
  openMenu,
  onSetEditContent,
  onStartEdit,
  onCancelEdit,
  onSaveEdit,
  onDelete,
  onReply,
  onToggleMenu,
}: {
  comment: Comment;
  currentUserId: string;
  editingId: string | null;
  editContent: string;
  openMenu: string | null;
  onSetEditContent: (c: string) => void;
  onStartEdit: (id: string, content: string) => void;
  onCancelEdit: () => void;
  onSaveEdit: (id: string) => void;
  onDelete: (id: string) => void;
  onReply: (id: string) => void;
  onToggleMenu: (id: string) => void;
}) {
  const isOwner = comment.author.id === currentUserId;
  const isEditing = editingId === comment.id;
  const initials = comment.author.name
    .split(' ')
    .map((n) => n[0])
    .join('')
    .slice(0, 2)
    .toUpperCase();

  return (
    <div className="group">
      <div className="flex gap-3">
        {/* Avatar */}
        {comment.author.avatar_url ? (
          <img
            src={comment.author.avatar_url}
            alt={comment.author.name}
            className="h-8 w-8 shrink-0 rounded-full"
          />
        ) : (
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-rdm-primary/20 text-xs font-semibold text-rdm-primary">
            {initials}
          </div>
        )}

        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <span className="text-sm font-medium text-rdm-text-primary">
              {comment.author.name}
            </span>
            <span className="text-xs text-rdm-text-muted">
              {formatDistanceToNow(new Date(comment.created_at), {
                addSuffix: true,
              })}
            </span>
            {comment.created_at !== comment.updated_at && (
              <span className="text-xs text-rdm-text-muted italic">
                (edited)
              </span>
            )}
          </div>

          {isEditing ? (
            <div className="mt-1 space-y-2">
              <textarea
                value={editContent}
                onChange={(e) => onSetEditContent(e.target.value)}
                rows={2}
                className={cn(
                  'w-full resize-none rounded-lg border border-rdm-primary bg-rdm-bg-dark px-3 py-2 text-sm text-rdm-text-primary',
                  'focus:outline-none focus:ring-2 focus:ring-rdm-primary/50',
                )}
                autoFocus
              />
              <div className="flex gap-2">
                <Button variant="primary" size="sm" onClick={() => onSaveEdit(comment.id)}>
                  Save
                </Button>
                <Button variant="ghost" size="sm" onClick={onCancelEdit}>
                  Cancel
                </Button>
              </div>
            </div>
          ) : (
            <p className="mt-0.5 text-sm text-rdm-text-primary whitespace-pre-wrap">
              {comment.content}
            </p>
          )}

          {/* Actions */}
          {!isEditing && (
            <div className="mt-1 flex items-center gap-2 opacity-0 group-hover:opacity-100 transition-opacity">
              <button
                onClick={() => onReply(comment.id)}
                className="flex items-center gap-1 text-xs text-rdm-text-muted hover:text-rdm-primary transition-colors"
              >
                <Reply className="h-3 w-3" />
                Reply
              </button>

              {isOwner && (
                <div className="relative">
                  <button
                    onClick={() => onToggleMenu(comment.id)}
                    className="rounded p-1 text-rdm-text-muted hover:bg-rdm-bg-light hover:text-rdm-text-primary transition-colors"
                  >
                    <MoreHorizontal className="h-3 w-3" />
                  </button>
                  {openMenu === comment.id && (
                    <div className="absolute left-0 top-full z-10 mt-1 w-32 rounded-lg border border-rdm-bg-light bg-rdm-bg-surface shadow-xl">
                      <button
                        className="flex w-full items-center gap-2 px-3 py-2 text-xs text-rdm-text-primary hover:bg-rdm-bg-light transition-colors"
                        onClick={() => {
                          onStartEdit(comment.id, comment.content);
                          onToggleMenu(comment.id);
                        }}
                      >
                        <Edit3 className="h-3 w-3" />
                        Edit
                      </button>
                      <button
                        className="flex w-full items-center gap-2 px-3 py-2 text-xs text-rdm-error hover:bg-rdm-error/10 transition-colors"
                        onClick={() => {
                          onDelete(comment.id);
                          onToggleMenu(comment.id);
                        }}
                      >
                        <Trash2 className="h-3 w-3" />
                        Delete
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Replies */}
      {comment.replies && comment.replies.length > 0 && (
        <div className="ml-11 mt-3 space-y-3 border-l-2 border-rdm-bg-light pl-4">
          {comment.replies.map((reply) => (
            <CommentItem
              key={reply.id}
              comment={reply}
              currentUserId={currentUserId}
              editingId={editingId}
              editContent={editContent}
              openMenu={openMenu}
              onSetEditContent={onSetEditContent}
              onStartEdit={onStartEdit}
              onCancelEdit={onCancelEdit}
              onSaveEdit={onSaveEdit}
              onDelete={onDelete}
              onReply={onReply}
              onToggleMenu={onToggleMenu}
            />
          ))}
        </div>
      )}
    </div>
  );
}
