import { useEffect, useState } from "react";
import { getProcessingProgress } from "../../api/client";

/** Live per-clip progress card shown while a job's clips are being sliced. */
export default function ProcessingProgress({ jobId }) {
  const [progress, setProgress] = useState(null);

  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const res = await getProcessingProgress(jobId);
        if (active) setProgress(res.data);
      } catch {
        // ignore transient errors; next poll will retry
      }
    };
    poll();
    const interval = setInterval(poll, 2000);
    return () => {
      active = false;
      clearInterval(interval);
    };
  }, [jobId]);

  const total = progress?.total || 0;
  const completed = progress?.completed || 0;
  const errors = progress?.errors || 0;
  const clips = progress?.clips || [];
  const currentClipId = progress?.current_clip;
  const percent = total > 0 ? Math.round((completed / total) * 100) : 0;

  return (
    <div className="bg-slate-900 border border-slate-800 rounded-2xl overflow-hidden mt-6">
      <div className="px-6 py-5 border-b border-slate-800">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 border-3 border-slate-700 border-t-orange-500 rounded-full animate-spin" />
          <div>
            <h2 className="text-lg font-semibold text-slate-100">Processing Clips</h2>
            <p className="text-xs text-slate-500">
              Slicing games, generating thumbnails
              {total > 0 ? ` — ${completed}/${total} complete` : ""}
            </p>
          </div>
        </div>
      </div>

      <div className="px-6 py-4 border-b border-slate-800/50">
        <div className="flex items-center justify-between mb-2">
          <span className="text-xs font-medium text-slate-400">Overall Progress</span>
          <span className="text-xs font-mono text-slate-500">{percent}%</span>
        </div>
        <div className="h-2 bg-slate-800 rounded-full overflow-hidden">
          <div
            className="h-full bg-gradient-to-r from-orange-500 to-amber-400 rounded-full transition-all duration-700 ease-out"
            style={{ width: `${percent}%` }}
          />
        </div>
      </div>

      {clips.length > 0 && (
        <div className="px-6 py-4 space-y-1">
          {clips.map((clip, i) => {
            const isCurrent = clip.clip_id === currentClipId;
            const isDone = clip.status === "done";
            const isError = clip.status === "error";
            return (
              <div
                key={clip.clip_id}
                className={`flex items-center gap-3 px-3 py-2 rounded-lg transition-colors ${isCurrent ? "bg-slate-800/80" : ""}`}
              >
                <div
                  className={`w-6 h-6 rounded-full flex items-center justify-center text-xs shrink-0 ${isDone ? "bg-green-600/20 text-green-400" : isError ? "bg-red-600/20 text-red-400" : isCurrent ? "bg-orange-600/20 text-orange-400" : "bg-slate-800 text-slate-600"}`}
                >
                  {isDone ? "✓" : isError ? "✕" : isCurrent ? "⚡" : i + 1}
                </div>
                <span
                  className={`text-sm font-medium flex-1 ${isDone ? "text-green-400/70" : isError ? "text-red-400/70" : isCurrent ? "text-slate-200" : "text-slate-600"}`}
                >
                  Game {i + 1}
                </span>
                <span
                  className={`text-xs ${isDone ? "text-green-600" : isError ? "text-red-600" : isCurrent ? "text-orange-400 animate-pulse" : "text-slate-700"}`}
                >
                  {isDone ? "Done" : isError ? "Failed" : isCurrent ? "Processing..." : "Pending"}
                </span>
              </div>
            );
          })}
        </div>
      )}

      <div className="px-6 py-3 bg-slate-950/50 border-t border-slate-800/30">
        <p className="text-[11px] text-slate-600 text-center">
          {errors > 0
            ? `${errors} clip${errors > 1 ? "s" : ""} failed — you can retry them later.`
            : "VOD is downloaded once and all clips are sliced sequentially. This page updates automatically."}
        </p>
      </div>
    </div>
  );
}
