import React, { useCallback, useRef, useState } from 'react';

interface SplitPaneProps {
  left: React.ReactNode;
  right: React.ReactNode;
  initialLeftPercent?: number;
  minLeftPercent?: number;
  maxLeftPercent?: number;
  className?: string;
}

export const SplitPane: React.FC<SplitPaneProps> = ({
  left,
  right,
  initialLeftPercent = 45,
  minLeftPercent = 25,
  maxLeftPercent = 72,
  className = '',
}) => {
  const [leftPct, setLeftPct] = useState(initialLeftPercent);
  const containerRef = useRef<HTMLDivElement>(null);
  const draggingRef = useRef(false);

  const onPointerDown = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      e.preventDefault();
      draggingRef.current = true;
      e.currentTarget.setPointerCapture(e.pointerId);
    },
    []
  );

  const onPointerMove = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (!draggingRef.current || !containerRef.current) return;
      const rect = containerRef.current.getBoundingClientRect();
      if (rect.width <= 0) return;
      const next = ((e.clientX - rect.left) / rect.width) * 100;
      setLeftPct(Math.max(minLeftPercent, Math.min(maxLeftPercent, next)));
    },
    [minLeftPercent, maxLeftPercent]
  );

  const onPointerUp = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    if (!draggingRef.current) return;
    draggingRef.current = false;
    e.currentTarget.releasePointerCapture(e.pointerId);
  }, []);

  return (
    <div ref={containerRef} className={`flex h-full w-full overflow-hidden ${className}`}>
      <div
        className="h-full overflow-y-auto shrink-0"
        style={{ width: `${leftPct}%` }}
      >
        {left}
      </div>
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="调整左右两栏的宽度"
        aria-valuemin={minLeftPercent}
        aria-valuemax={maxLeftPercent}
        aria-valuenow={Math.round(leftPct)}
        tabIndex={0}
        onKeyDown={(e) => {
          if (!['ArrowLeft', 'ArrowRight', 'Home', 'End', 'Enter'].includes(e.key)) return;
          e.preventDefault();
          const step = e.key === 'ArrowLeft' ? -5 : 5;
          const next = e.key === 'Home' ? minLeftPercent : e.key === 'End' ? maxLeftPercent
            : e.key === 'Enter' ? initialLeftPercent : leftPct + step;
          setLeftPct(Math.max(minLeftPercent, Math.min(maxLeftPercent, next)));
        }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onDoubleClick={() => setLeftPct(initialLeftPercent)}
        className="w-1.5 shrink-0 cursor-col-resize bg-transparent hover:bg-blue-500/25 active:bg-blue-500/40 transition-colors flex items-center justify-center group"
      >
        <div className="w-px h-full bg-slate-200 dark:bg-slate-800 group-hover:bg-blue-500 transition-colors" />
      </div>
      <div className="flex-1 min-w-0 h-full overflow-hidden">{right}</div>
    </div>
  );
};

export default SplitPane;
