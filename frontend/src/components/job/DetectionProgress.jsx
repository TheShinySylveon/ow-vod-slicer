import { useEffect, useState } from "react";
import { getDetectionProgress } from "../../api/client";
import StepProgress from "../StepProgress";
import { formatTime } from "../../utils/time";
import { DETECTION_PHASES, DETECTION_STEPS } from "./helpers";

/** Full-page live progress view shown while a job is detecting games. */
export default function DetectionProgress({ jobId }) {
  const [progress, setProgress] = useState(null);

  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const res = await getDetectionProgress(jobId);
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

  const phase = progress?.phase || "unknown";
  const phaseInfo = DETECTION_PHASES[phase] || DETECTION_PHASES.unknown;
  const phasePercent = progress?.percentage || 0;
  const detail = progress?.detail || "";
  const current = progress?.current || 0;
  const total = progress?.total || 0;
  const stepIdx = DETECTION_STEPS.indexOf(phase);

  // Each step is an equal slice of the overall bar; the current step fills by its own percentage
  let overall = 0;
  if (phase === "complete") overall = 100;
  else if (stepIdx >= 0) {
    const slice = 100 / DETECTION_STEPS.length;
    overall = stepIdx * slice + (phasePercent / 100) * slice;
  }

  return (
    <div className="max-w-7xl mx-auto px-4 py-8">
      <StepProgress currentStep="detecting" />
      <div className="max-w-2xl mx-auto mt-12">
        <div className="bg-slate-900 border border-slate-800 rounded-2xl overflow-hidden">
          <div className="px-6 py-5 border-b border-slate-800">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 border-3 border-slate-700 border-t-yellow-500 rounded-full animate-spin" />
              <div>
                <h2 className="text-lg font-semibold text-slate-100">Detecting Games</h2>
                <p className="text-xs text-slate-500">Analyzing your VOD for Overwatch matches</p>
              </div>
            </div>
          </div>

          <div className="px-6 py-4 border-b border-slate-800/50">
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs font-medium text-slate-400">Overall Progress</span>
              <span className="text-xs font-mono text-slate-500">{Math.round(overall)}%</span>
            </div>
            <div className="h-2 bg-slate-800 rounded-full overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-yellow-500 to-amber-400 rounded-full transition-all duration-700 ease-out"
                style={{ width: `${overall}%` }}
              />
            </div>
          </div>

          {progress?.extra?.latest_frame_url && (
            <div className="mx-6 mt-4 rounded-lg overflow-hidden border border-slate-700/50">
              <img
                key={progress.extra.latest_frame_ts}
                src={progress.extra.latest_frame_url}
                alt="Detection preview"
                className="w-full max-h-48 object-contain bg-black"
                style={{ transition: "opacity 0.3s ease-in-out" }}
                onLoad={(e) => {
                  e.target.style.opacity = 1;
                }}
                onLoadStart={(e) => {
                  if (e.target) e.target.style.opacity = 0.5;
                }}
              />
              <div className="px-3 py-1.5 bg-slate-800/80 flex items-center justify-between text-xs text-slate-400">
                <span>Frame at {formatTime(progress.extra.latest_frame_ts)}</span>
                <span className="text-purple-400 animate-pulse">Claude is analyzing...</span>
              </div>
            </div>
          )}

          <div className="px-6 py-4 space-y-1">
            {DETECTION_STEPS.map((step, i) => {
              const info = DETECTION_PHASES[step];
              const isActive = step === phase;
              const isDone = stepIdx > i || phase === "complete";
              return (
                <div
                  key={step}
                  className={`flex items-center gap-3 px-3 py-2.5 rounded-lg transition-colors ${isActive ? "bg-slate-800/80" : ""}`}
                >
                  <div
                    className={`w-6 h-6 rounded-full flex items-center justify-center text-xs shrink-0 ${isDone ? "bg-green-600/20 text-green-400" : isActive ? "bg-yellow-600/20 text-yellow-400" : "bg-slate-800 text-slate-600"}`}
                  >
                    {isDone ? "✓" : isActive ? info.icon : i + 1}
                  </div>
                  <span
                    className={`text-sm font-medium flex-1 ${isDone ? "text-green-400/70" : isActive ? "text-slate-200" : "text-slate-600"}`}
                  >
                    {info.label}
                  </span>
                  {isActive && total > 0 && (
                    <span className="text-xs font-mono text-slate-400">
                      {current}/{total}
                    </span>
                  )}
                  {isDone && <span className="text-xs text-green-600">Done</span>}
                </div>
              );
            })}
          </div>

          {phase !== "unknown" && phase !== "complete" && (
            <div className="px-6 py-4 border-t border-slate-800/50">
              {total > 0 && (
                <div className="mb-3">
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-xs text-slate-500">{phaseInfo.label}</span>
                    <span className="text-xs font-mono text-slate-500">{Math.round(phasePercent)}%</span>
                  </div>
                  <div className="h-1.5 bg-slate-800 rounded-full overflow-hidden">
                    <div
                      className="h-full bg-slate-500 rounded-full transition-all duration-500 ease-out"
                      style={{ width: `${phasePercent}%` }}
                    />
                  </div>
                </div>
              )}
              {detail && <p className="text-xs text-slate-500 leading-relaxed">{detail}</p>}
            </div>
          )}

          <div className="px-6 py-3 bg-slate-950/50 border-t border-slate-800/30">
            <p className="text-[11px] text-slate-600 text-center">
              {phase === "classifying"
                ? "AI is looking at frames from your VOD to identify game states. This is usually the longest step."
                : phase === "refining"
                  ? "Zooming in on each game boundary for precise start and end timing."
                  : phase === "extracting"
                    ? "Pulling frames from your VOD for analysis."
                    : "This page updates automatically — feel free to leave and come back."}
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
