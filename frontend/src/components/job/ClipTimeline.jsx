import { formatTime } from "../../utils/time";

/**
 * Zoomed timeline around the selected clip (clip ± `clipBuffer` seconds) with
 * draggable IN/OUT markers, playhead and tick labels.
 */
export default function ClipTimeline({ selectedClip, color, currentTime, duration, onSeek, onMarkerDrag, clipBuffer }) {
  if (!selectedClip) return null;

  const viewStart = Math.max(0, selectedClip.start_ts - clipBuffer);
  const viewEnd = Math.min(duration, selectedClip.end_ts + clipBuffer);
  const viewSpan = viewEnd - viewStart;
  const toPercent = (time) => (viewSpan > 0 ? ((time - viewStart) / viewSpan) * 100 : 0);

  const clipLength = selectedClip.end_ts - selectedClip.start_ts;

  return (
    <div className="space-y-1">
      <div
        className="relative h-12 bg-slate-950 rounded-lg overflow-hidden cursor-pointer select-none"
        onClick={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          onSeek(viewStart + ((e.clientX - rect.left) / rect.width) * viewSpan);
        }}
      >
        {/* Dimmed regions outside the clip */}
        <div
          className="absolute top-0 h-full bg-slate-900/60 pointer-events-none"
          style={{ left: 0, width: `${toPercent(selectedClip.start_ts)}%` }}
        />
        <div
          className="absolute top-0 h-full bg-slate-900/60 pointer-events-none"
          style={{ left: `${toPercent(selectedClip.end_ts)}%`, right: 0 }}
        />
        <div
          className={`absolute top-0 h-full ${color.bg} opacity-30`}
          style={{
            left: `${toPercent(selectedClip.start_ts)}%`,
            width: `${toPercent(selectedClip.end_ts) - toPercent(selectedClip.start_ts)}%`,
          }}
        />

        {/* IN marker */}
        <div
          className="absolute top-0 h-full w-1 bg-green-400 cursor-col-resize z-20 group/start"
          style={{ left: `${toPercent(selectedClip.start_ts)}%` }}
          onMouseDown={(e) => onMarkerDrag("start", e)}
        >
          <div className="absolute -left-2 top-0 h-full w-5 hover:bg-green-400/10 transition-colors" />
          <div className="absolute -top-0.5 left-1/2 -translate-x-1/2 w-3 h-3 bg-green-400 rounded-full border-2 border-slate-900" />
          <div className="absolute top-4 left-1/2 -translate-x-1/2 bg-green-900/90 border border-green-500/50 rounded px-1.5 py-0.5 text-[9px] text-green-300 whitespace-nowrap opacity-0 group-hover/start:opacity-100 transition-opacity pointer-events-none z-30">
            IN {formatTime(selectedClip.start_ts)}
          </div>
        </div>

        {/* OUT marker */}
        <div
          className="absolute top-0 h-full w-1 bg-red-400 cursor-col-resize z-20 group/end"
          style={{ left: `${toPercent(selectedClip.end_ts)}%` }}
          onMouseDown={(e) => onMarkerDrag("end", e)}
        >
          <div className="absolute -left-2 top-0 h-full w-5 hover:bg-red-400/10 transition-colors" />
          <div className="absolute -top-0.5 left-1/2 -translate-x-1/2 w-3 h-3 bg-red-400 rounded-full border-2 border-slate-900" />
          <div className="absolute top-4 left-1/2 -translate-x-1/2 bg-red-900/90 border border-red-500/50 rounded px-1.5 py-0.5 text-[9px] text-red-300 whitespace-nowrap opacity-0 group-hover/end:opacity-100 transition-opacity pointer-events-none z-30">
            OUT {formatTime(selectedClip.end_ts)}
          </div>
        </div>

        {/* Playhead */}
        <div
          className="absolute top-0 h-full w-0.5 bg-white shadow-lg shadow-white/30 pointer-events-none z-10"
          style={{ left: `${toPercent(currentTime)}%` }}
        />

        {/* Tick labels every 30s (60s for spans over 10 minutes), max 21 ticks */}
        <div className="absolute bottom-0 left-0 right-0 h-4 pointer-events-none flex items-end">
          {Array.from({ length: Math.min(20, Math.ceil(viewSpan / 30)) + 1 }).map((_, i) => {
            const tickTime = viewStart + i * (viewSpan > 600 ? 60 : 30);
            if (tickTime > viewEnd) return null;
            return (
              <div
                key={i}
                className="absolute bottom-0 text-[8px] text-slate-600"
                style={{ left: `${toPercent(tickTime)}%` }}
              >
                <div className="w-px h-2 bg-slate-700 mb-0.5" />
                {formatTime(tickTime)}
              </div>
            );
          })}
        </div>
      </div>

      <div className="flex items-center justify-between text-[10px] text-slate-600 px-1">
        <span>
          {formatTime(viewStart)} (-{Math.round(clipBuffer)}s buffer)
        </span>
        <span className="text-slate-400 font-medium">
          Clip: {formatTime(selectedClip.start_ts)} → {formatTime(selectedClip.end_ts)}
          <span className="text-slate-600 ml-1">
            ({Math.floor(clipLength / 60)}m {Math.floor(clipLength % 60)}s)
          </span>
        </span>
        <span>
          {formatTime(viewEnd)} (+{Math.round(clipBuffer)}s buffer)
        </span>
      </div>
    </div>
  );
}
