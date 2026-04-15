'use client';

import { useState, useCallback, useRef, useEffect } from 'react';
import { cn } from '@/utils/cn';
import { Card, CardHeader, CardBody } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import {
  Copy,
  Check,
  Download,
  Code2,
  ChevronDown,
  ChevronUp,
  WrapText,
} from 'lucide-react';

interface SQLPreviewProps {
  sql: string;
  title?: string;
  dialect?: 'postgresql' | 'mysql' | 'sqlite' | 'generic';
  lineNumbers?: boolean;
  maxHeight?: number;
  className?: string;
}

// Simple SQL syntax highlighting (keywords, strings, numbers, comments)
function highlightSQL(sql: string): React.ReactNode[] {
  const keywords = new Set([
    'SELECT', 'FROM', 'WHERE', 'INSERT', 'INTO', 'VALUES', 'UPDATE', 'SET',
    'DELETE', 'CREATE', 'TABLE', 'ALTER', 'DROP', 'INDEX', 'JOIN', 'LEFT',
    'RIGHT', 'INNER', 'OUTER', 'ON', 'AS', 'AND', 'OR', 'NOT', 'NULL',
    'IS', 'IN', 'BETWEEN', 'LIKE', 'ORDER', 'BY', 'GROUP', 'HAVING',
    'LIMIT', 'OFFSET', 'UNION', 'ALL', 'DISTINCT', 'CASE', 'WHEN', 'THEN',
    'ELSE', 'END', 'IF', 'EXISTS', 'PRIMARY', 'KEY', 'FOREIGN', 'REFERENCES',
    'CONSTRAINT', 'DEFAULT', 'AUTO_INCREMENT', 'SERIAL', 'CASCADE',
    'VARCHAR', 'INT', 'INTEGER', 'BIGINT', 'TEXT', 'BOOLEAN', 'DATE',
    'TIMESTAMP', 'FLOAT', 'DOUBLE', 'DECIMAL', 'NUMERIC', 'WITH',
    'BEGIN', 'COMMIT', 'ROLLBACK', 'TRANSACTION', 'COALESCE', 'CAST',
    'COUNT', 'SUM', 'AVG', 'MIN', 'MAX', 'TRUE', 'FALSE', 'ASC', 'DESC',
  ]);

  const tokens: React.ReactNode[] = [];
  let remaining = sql;
  let key = 0;

  while (remaining.length > 0) {
    // Comments: -- or /* */
    if (remaining.startsWith('--')) {
      const end = remaining.indexOf('\n');
      const comment = end === -1 ? remaining : remaining.slice(0, end);
      tokens.push(
        <span key={key++} className="text-rdm-text-muted/60 italic">
          {comment}
        </span>,
      );
      remaining = end === -1 ? '' : remaining.slice(end);
      continue;
    }

    // Strings
    if (remaining.startsWith("'")) {
      const end = remaining.indexOf("'", 1);
      const str = end === -1 ? remaining : remaining.slice(0, end + 1);
      tokens.push(
        <span key={key++} className="text-rdm-success">
          {str}
        </span>,
      );
      remaining = end === -1 ? '' : remaining.slice(end + 1);
      continue;
    }

    // Numbers
    const numMatch = remaining.match(/^(\d+(\.\d+)?)/);
    if (numMatch && (remaining.length === numMatch[0].length || /\W/.test(remaining[numMatch[0].length]))) {
      tokens.push(
        <span key={key++} className="text-rdm-warning">
          {numMatch[0]}
        </span>,
      );
      remaining = remaining.slice(numMatch[0].length);
      continue;
    }

    // Words (potential keywords)
    const wordMatch = remaining.match(/^([a-zA-Z_]\w*)/);
    if (wordMatch) {
      const word = wordMatch[0];
      if (keywords.has(word.toUpperCase())) {
        tokens.push(
          <span key={key++} className="text-rdm-primary font-semibold">
            {word}
          </span>,
        );
      } else {
        tokens.push(
          <span key={key++} className="text-rdm-text-primary">
            {word}
          </span>,
        );
      }
      remaining = remaining.slice(word.length);
      continue;
    }

    // Operators and punctuation
    tokens.push(
      <span key={key++} className="text-rdm-accent">
        {remaining[0]}
      </span>,
    );
    remaining = remaining.slice(1);
  }

  return tokens;
}

export function SQLPreview({
  sql,
  title = 'Generated SQL',
  dialect = 'generic',
  lineNumbers = true,
  maxHeight = 400,
  className,
}: SQLPreviewProps) {
  const [copied, setCopied] = useState(false);
  const [isExpanded, setIsExpanded] = useState(false);
  const [wordWrap, setWordWrap] = useState(false);
  const codeRef = useRef<HTMLPreElement>(null);

  const lines = sql.split('\n');
  const isLong = lines.length > 20;

  const displayLines = isExpanded || !isLong ? lines : lines.slice(0, 20);

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(sql);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Fallback
      const textarea = document.createElement('textarea');
      textarea.value = sql;
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  }, [sql]);

  const handleDownload = useCallback(() => {
    const blob = new Blob([sql], { type: 'text/sql' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'mapping-query.sql';
    a.click();
    URL.revokeObjectURL(url);
  }, [sql]);

  return (
    <Card className={className}>
      <CardHeader>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Code2 className="h-4 w-4 text-rdm-primary" />
            <h3 className="text-sm font-semibold text-rdm-text-primary">
              {title}
            </h3>
            <Badge variant="neutral" size="sm">
              {dialect.toUpperCase()}
            </Badge>
            <Badge variant="neutral" size="sm">
              {lines.length} lines
            </Badge>
          </div>
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setWordWrap(!wordWrap)}
              className={wordWrap ? 'text-rdm-primary' : ''}
            >
              <WrapText className="h-3.5 w-3.5" />
            </Button>
            <Button variant="ghost" size="sm" onClick={handleDownload}>
              <Download className="h-3.5 w-3.5" />
            </Button>
            <Button
              variant={copied ? 'primary' : 'outline'}
              size="sm"
              onClick={handleCopy}
              leftIcon={
                copied ? (
                  <Check className="h-3.5 w-3.5" />
                ) : (
                  <Copy className="h-3.5 w-3.5" />
                )
              }
            >
              {copied ? 'Copied' : 'Copy'}
            </Button>
          </div>
        </div>
      </CardHeader>
      <CardBody className="p-0">
        <div
          className="overflow-auto bg-rdm-bg-dark"
          style={{ maxHeight: isExpanded ? undefined : maxHeight }}
        >
          <pre
            ref={codeRef}
            className={cn(
              'p-4 text-sm font-mono leading-relaxed',
              wordWrap && 'whitespace-pre-wrap break-words',
            )}
          >
            {displayLines.map((line, idx) => (
              <div key={idx} className="flex">
                {lineNumbers && (
                  <span className="mr-4 inline-block w-8 select-none text-right text-rdm-text-muted/40">
                    {idx + 1}
                  </span>
                )}
                <span className="flex-1">{highlightSQL(line)}</span>
              </div>
            ))}
          </pre>
        </div>

        {isLong && (
          <button
            onClick={() => setIsExpanded(!isExpanded)}
            className="flex w-full items-center justify-center gap-1 border-t border-rdm-bg-light py-2 text-xs text-rdm-text-muted hover:text-rdm-primary hover:bg-rdm-bg-light/30 transition-colors"
          >
            {isExpanded ? (
              <>
                <ChevronUp className="h-3 w-3" />
                Collapse ({lines.length - 20} more lines)
              </>
            ) : (
              <>
                <ChevronDown className="h-3 w-3" />
                Show all ({lines.length - 20} more lines)
              </>
            )}
          </button>
        )}
      </CardBody>
    </Card>
  );
}
