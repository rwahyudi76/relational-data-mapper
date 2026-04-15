/**
 * FlowAnimation — Animated particles on mapping edges during execution.
 *
 * Renders animated dots/particles flowing along edges in the mapping canvas
 * to visually indicate active data transfer during ETL execution.
 *
 * Features:
 *   - Particle animation along Bezier curve edges
 *   - Speed proportional to throughput (rows/sec)
 *   - Color indicates status: blue=active, green=success, red=error
 *   - Particle count scales with batch size
 *   - Pause/resume with job execution state
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';

// ── Types ─────────────────────────────────────────────────────────────────────

interface Particle {
  id: string;
  edgeId: string;
  progress: number; // 0..1 along the edge
  speed: number;    // progress per frame
  color: string;
  size: number;
}

interface EdgePath {
  id: string;
  sourceX: number;
  sourceY: number;
  targetX: number;
  targetY: number;
  status: 'idle' | 'active' | 'success' | 'error';
  throughput: number; // rows/sec
}

interface FlowAnimationProps {
  edges: EdgePath[];
  isExecuting: boolean;
  className?: string;
}

// ── Constants ─────────────────────────────────────────────────────────────────

const STATUS_COLORS: Record<string, string> = {
  idle: '#94A3B8',
  active: '#3B82F6',
  success: '#10B981',
  error: '#EF4444',
};

const BASE_SPEED = 0.005;
const MAX_PARTICLES_PER_EDGE = 8;
const PARTICLE_RADIUS = 3;

// ── Helpers ───────────────────────────────────────────────────────────────────

/**
 * Compute a point along a cubic Bezier curve at parameter t.
 *
 * TODO: Use actual React Flow edge path data instead of synthetic Bezier.
 * TODO: Support different edge types (step, smoothstep, straight).
 */
function bezierPoint(
  sx: number, sy: number,
  tx: number, ty: number,
  t: number,
): { x: number; y: number } {
  // Simple quadratic Bezier with a midpoint control
  const cx = (sx + tx) / 2;
  const cy = Math.min(sy, ty) - 40;
  const u = 1 - t;
  return {
    x: u * u * sx + 2 * u * t * cx + t * t * tx,
    y: u * u * sy + 2 * u * t * cy + t * t * ty,
  };
}

function generateId(): string {
  return `p-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

// ── Component ─────────────────────────────────────────────────────────────────

export const FlowAnimation: React.FC<FlowAnimationProps> = ({
  edges,
  isExecuting,
  className = '',
}) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const particlesRef = useRef<Particle[]>([]);
  const animFrameRef = useRef<number>(0);

  // Spawn particles for active edges
  const spawnParticles = useCallback(() => {
    const activeEdges = edges.filter((e) => e.status === 'active');
    const newParticles: Particle[] = [];

    for (const edge of activeEdges) {
      const existing = particlesRef.current.filter((p) => p.edgeId === edge.id);
      const count = Math.min(
        Math.max(1, Math.floor(edge.throughput / 100)),
        MAX_PARTICLES_PER_EDGE,
      );

      if (existing.length < count) {
        newParticles.push({
          id: generateId(),
          edgeId: edge.id,
          progress: 0,
          speed: BASE_SPEED + (edge.throughput / 10000) * BASE_SPEED,
          color: STATUS_COLORS[edge.status],
          size: PARTICLE_RADIUS,
        });
      }
    }

    particlesRef.current = [...particlesRef.current, ...newParticles];
  }, [edges]);

  // Animation loop
  const animate = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    // Update and draw particles
    const edgeMap = new Map(edges.map((e) => [e.id, e]));
    const alive: Particle[] = [];

    for (const particle of particlesRef.current) {
      particle.progress += particle.speed;
      if (particle.progress > 1) continue; // Remove completed particles

      const edge = edgeMap.get(particle.edgeId);
      if (!edge) continue;

      const { x, y } = bezierPoint(
        edge.sourceX, edge.sourceY,
        edge.targetX, edge.targetY,
        particle.progress,
      );

      // Draw particle with glow
      ctx.beginPath();
      ctx.arc(x, y, particle.size, 0, Math.PI * 2);
      ctx.fillStyle = particle.color;
      ctx.shadowColor = particle.color;
      ctx.shadowBlur = 8;
      ctx.fill();
      ctx.shadowBlur = 0;

      alive.push(particle);
    }

    particlesRef.current = alive;

    if (isExecuting) {
      spawnParticles();
      animFrameRef.current = requestAnimationFrame(animate);
    }
  }, [edges, isExecuting, spawnParticles]);

  useEffect(() => {
    if (isExecuting) {
      animFrameRef.current = requestAnimationFrame(animate);
    }
    return () => {
      if (animFrameRef.current) {
        cancelAnimationFrame(animFrameRef.current);
      }
    };
  }, [isExecuting, animate]);

  /**
   * TODO: Match canvas size to React Flow viewport.
   * TODO: Add particle trail/fade effect for smoother visuals.
   * TODO: Add pulse effect at source and target nodes.
   * TODO: Handle window resize events.
   * TODO: Support dark/light theme colors.
   */

  return (
    <canvas
      ref={canvasRef}
      className={`flow-animation-overlay pointer-events-none absolute inset-0 ${className}`}
      width={1920}
      height={1080}
      style={{ zIndex: 10 }}
    />
  );
};

export default FlowAnimation;
