import { CLIP_COLORS } from "./helpers";

/** Thin full-VOD timeline showing every game segment, the scoped zoom window and the playhead. */
export default function OverviewTimeline({
  splits,
  selectedClipIdx,
  duration,
  currentTime,
  onSeek,
  onSelectClip,
  selectedClip,
  color,
  scopedStart,
  scopedEnd,
}) {
  const toPercent = (time) => (duration > 0 ? (time / duration) * 100 : 0);
  const widthPercent = (start, end) => (duration > 0 ? ((end - start) / duration) * 100 : 0);

  return (
    <div
      className="relative h-6 bg-slate-950 rounded overflow-hidden cursor-pointer"
      onClick={(e) => {
        const rect = e.currentTarget.getBoundingClientRect();
        onSeek(((e.clientX - rect.left) / rect.width) * duration);
      }}
    >
      {splits.map((clip, idx) => (
        <div
          key={idx}
          className={`absolute top-0 h-full ${clip.needs_review ? "bg-orange-500" : CLIP_COLORS[idx % CLIP_COLORS.length].bg} ${selectedClipIdx === idx ? "opacity-70" : "opacity-25"} cursor-pointer transition-opacity`}
          style={{
            left: `${toPercent(clip.start_ts)}%`,
            width: `${widthPercent(clip.start_ts, clip.end_ts)}%`,
          }}
          onClick={(e) => {
            e.stopPropagation();
            onSelectClip(idx);
          }}
        />
      ))}
      {selectedClip && (
        <div
          className={`absolute top-0 h-full border ${color.border} pointer-events-none`}
          style={{
            left: `${toPercent(selectedClip.start_ts)}%`,
            width: `${widthPercent(selectedClip.start_ts, selectedClip.end_ts)}%`,
          }}
        />
      )}
      {selectedClip && (
        <div
          className="absolute top-0 h-full border border-white/20 bg-white/5 pointer-events-none rounded-sm"
          style={{ left: `${toPercent(scopedStart)}%`, width: `${widthPercent(scopedStart, scopedEnd)}%` }}
        />
      )}
      <div
        className="absolute top-0 h-full w-0.5 bg-white pointer-events-none z-10"
        style={{ left: `${toPercent(currentTime)}%` }}
      />
    </div>
  );
}
