/**
 * TimeTravel — Timeline slider to replay job execution history.
 *
 * Allows users to scrub through the execution timeline of an ETL job,
 * seeing the state of data at each batch/checkpoint.
 *
 * Features:
 *   - Horizontal timeline slider with batch markers
 *   - Playback controls (play, pause, step forward/back)
 *   - Snapshot preview showing data state at selected point
 *   - Error markers on timeline
 *   - Speed control for playback
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';

// ── Types ─────────────────────────────────────────────────────────────────────

interface TimelineEvent {
  id: string;
  timestamp: string;       // ISO datetime
  batchIndex: number;
  rowsProcessed: number;
  totalRows: number;
  status: 'processing' | 'completed' | 'error' | 'checkpoint';
  errorMessage?: string;
  snapshotData?: Record<string, unknown>[];
}

interface TimeTravelProps {
  jobId: string;
  events: TimelineEvent[];
  onEventSelect: (event: TimelineEvent) => void;
  className?: string;
}

// ── Component ─────────────────────────────────────────────────────────────────

export const TimeTravel: React.FC<TimeTravelProps> = ({
  jobId,
  events,
  onEventSelect,
  className = '',
}) => {
  const [currentIndex, setCurrentIndex] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [playbackSpeed, setPlaybackSpeed] = useState(1);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const currentEvent = events[currentIndex] ?? null;
  const progress = events.length > 0 ? ((currentIndex + 1) / events.length) * 100 : 0;

  // Playback logic
  useEffect(() => {
    if (isPlaying) {
      intervalRef.current = setInterval(() => {
        setCurrentIndex((prev) => {
          const next = prev + 1;
          if (next >= events.length) {
            setIsPlaying(false);
            return prev;
          }
          return next;
        });
      }, 1000 / playbackSpeed);
    }
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [isPlaying, playbackSpeed, events.length]);

  // Notify parent when selection changes
  useEffect(() => {
    if (currentEvent) {
      onEventSelect(currentEvent);
    }
  }, [currentIndex, currentEvent, onEventSelect]);

  const handleSliderChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const idx = parseInt(e.target.value, 10);
    setCurrentIndex(idx);
    setIsPlaying(false);
  }, []);

  const stepBack = useCallback(() => {
    setCurrentIndex((prev) => Math.max(0, prev - 1));
    setIsPlaying(false);
  }, []);

  const stepForward = useCallback(() => {
    setCurrentIndex((prev) => Math.min(events.length - 1, prev + 1));
    setIsPlaying(false);
  }, [events.length]);

  /**
   * TODO: Fetch timeline events from /api/jobs/{jobId}/timeline endpoint.
   * TODO: Add keyboard shortcuts (Space=play/pause, Left/Right=step).
   * TODO: Add zoom in/out on timeline for long-running jobs.
   * TODO: Show minimap of full timeline when zoomed in.
   * TODO: Add snapshot data preview panel below timeline.
   * TODO: Highlight error events with red markers and tooltips.
   */

  return (
    <div className={`time-travel-container bg-white rounded-lg shadow p-4 ${className}`}>
      {/* Header */}
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-semibold text-gray-700">
          Execution Timeline — Job {jobId.slice(0, 8)}
        </h3>
        <span className="text-xs text-gray-500">
          {currentEvent
            ? `Batch ${currentEvent.batchIndex} — ${currentEvent.rowsProcessed}/${currentEvent.totalRows} rows`
            : 'No events'}
        </span>
      </div>

      {/* Timeline slider */}
      <div className="relative mb-3">
        <input
          type="range"
          min={0}
          max={Math.max(0, events.length - 1)}
          value={currentIndex}
          onChange={handleSliderChange}
          className="w-full h-2 bg-gray-200 rounded-lg appearance-none cursor-pointer"
        />
        {/* Error markers */}
        <div className="absolute top-0 left-0 w-full h-2 pointer-events-none">
          {events.map((event, idx) =>
            event.status === 'error' ? (
              <div
                key={event.id}
                className="absolute w-2 h-2 bg-red-500 rounded-full -top-0.5"
                style={{ left: `${(idx / Math.max(1, events.length - 1)) * 100}%` }}
                title={event.errorMessage ?? 'Error'}
              />
            ) : null,
          )}
        </div>
      </div>

      {/* Controls */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <button
            onClick={stepBack}
            disabled={currentIndex === 0}
            className="px-2 py-1 text-sm bg-gray-100 rounded hover:bg-gray-200 disabled:opacity-50"
          >
            &laquo; Back
          </button>
          <button
            onClick={() => setIsPlaying(!isPlaying)}
            className="px-3 py-1 text-sm bg-blue-500 text-white rounded hover:bg-blue-600"
          >
            {isPlaying ? 'Pause' : 'Play'}
          </button>
          <button
            onClick={stepForward}
            disabled={currentIndex >= events.length - 1}
            className="px-2 py-1 text-sm bg-gray-100 rounded hover:bg-gray-200 disabled:opacity-50"
          >
            Forward &raquo;
          </button>
        </div>

        {/* Speed control */}
        <div className="flex items-center gap-2 text-sm text-gray-600">
          <span>Speed:</span>
          {[0.5, 1, 2, 4].map((speed) => (
            <button
              key={speed}
              onClick={() => setPlaybackSpeed(speed)}
              className={`px-2 py-0.5 rounded ${
                playbackSpeed === speed ? 'bg-blue-100 text-blue-700' : 'bg-gray-100'
              }`}
            >
              {speed}x
            </button>
          ))}
        </div>
      </div>

      {/* Progress bar */}
      <div className="mt-3 h-1 bg-gray-200 rounded-full">
        <div
          className="h-1 bg-blue-500 rounded-full transition-all duration-200"
          style={{ width: `${progress}%` }}
        />
      </div>

      {/* Current event detail */}
      {currentEvent && (
        <div className="mt-3 p-2 bg-gray-50 rounded text-xs text-gray-600">
          <div>Timestamp: {currentEvent.timestamp}</div>
          <div>Status: <span className={currentEvent.status === 'error' ? 'text-red-600' : 'text-green-600'}>{currentEvent.status}</span></div>
          {currentEvent.errorMessage && (
            <div className="text-red-600 mt-1">{currentEvent.errorMessage}</div>
          )}
        </div>
      )}
    </div>
  );
};

export default TimeTravel;
