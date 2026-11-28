import { Check, Map, Plus, Shield, Sparkles, Trash2, TriangleAlert, Trophy } from "lucide-react";
import { formatTime } from "../../utils/time";
import { CLIP_COLORS } from "./helpers";

/** Sidebar list of detected games with AI/Add actions and review progress. */
export default function GamesSidebar({
  splits,
  selectedClipIdx,
  approvedClips,
  onSelectClip,
  onRemoveClip,
  onAddSplit,
  onAnalyze,
  analyzing,
}) {
  return (
    <div className="w-72 shrink-0 space-y-3">
      <div className="flex items-center justify-between">
        <span className="text-sm font-semibold text-slate-400">Games</span>
        <div className="flex gap-1.5">
          <button
            onClick={onAnalyze}
            disabled={analyzing}
            className="flex items-center gap-1 px-2 py-1 bg-purple-600/20 border border-purple-500/30 hover:bg-purple-600/30 text-purple-300 text-xs font-medium rounded-md transition-colors disabled:opacity-50"
            title="Run AI analysis for YouTube title, description, and tags"
          >
            <Sparkles size={12} />
            {analyzing ? "..." : "AI"}
          </button>
          <button
            onClick={onAddSplit}
            className="flex items-center gap-1 px-2 py-1 bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-medium rounded-md transition-colors"
            title="Add a new game split at current position"
          >
            <Plus size={12} /> Add
          </button>
        </div>
      </div>

      <div className="space-y-1.5 max-h-[calc(100vh-320px)] overflow-y-auto pr-1">
        {splits.map((clip, idx) => {
          const color = CLIP_COLORS[idx % CLIP_COLORS.length];
          const isSelected = selectedClipIdx === idx;
          const isApproved = approvedClips.has(idx);
          const clipLength = clip.end_ts - clip.start_ts;
          return (
            <div
              key={idx}
              onClick={() => onSelectClip(idx)}
              className={`relative rounded-lg border cursor-pointer transition-all group ${isSelected ? `${color.border} bg-slate-800/80 ring-1 ${color.ring}` : isApproved ? "border-green-500/30 bg-green-500/5 hover:bg-slate-800/50" : "border-slate-700/50 bg-slate-800/30 hover:bg-slate-800/60"}`}
            >
              <div className={`absolute left-0 top-0 bottom-0 w-1 rounded-l-lg ${color.bg}`} />
              <div className="pl-4 pr-2 py-2.5">
                <div className="flex items-center justify-between mb-1">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold text-slate-200">Game {idx + 1}</span>
                    {clip.needs_review && (
                      <span
                        className="flex items-center gap-0.5 px-1.5 py-0.5 bg-orange-500/20 border border-orange-500/30 rounded text-[10px] text-orange-300"
                        title={"Duration exceeded 30min \\u2014 check timestamps manually"}
                      >
                        <TriangleAlert size={10} /> Review
                      </span>
                    )}
                    {isApproved && <Check size={14} className="text-green-400" />}
                  </div>
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      onRemoveClip(idx);
                    }}
                    className="opacity-0 group-hover:opacity-100 p-1 hover:bg-red-500/20 rounded transition-all"
                    title="Remove this game"
                  >
                    <Trash2 size={12} className="text-red-400" />
                  </button>
                </div>
                <div className="flex flex-wrap gap-1 mb-1.5">
                  {clip.hero && (
                    <span className="flex items-center gap-0.5 px-1.5 py-0.5 bg-blue-500/15 border border-blue-500/20 rounded text-[10px] text-blue-300">
                      <Shield size={8} /> {clip.hero}
                    </span>
                  )}
                  {clip.map_name && (
                    <span className="flex items-center gap-0.5 px-1.5 py-0.5 bg-emerald-500/15 border border-emerald-500/20 rounded text-[10px] text-emerald-300">
                      <Map size={8} /> {clip.map_name}
                    </span>
                  )}
                  {clip.game_result && (
                    <span
                      className={`flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] border ${clip.game_result === "victory" ? "bg-green-500/15 border-green-500/20 text-green-300" : clip.game_result === "defeat" ? "bg-red-500/15 border-red-500/20 text-red-300" : "bg-yellow-500/15 border-yellow-500/20 text-yellow-300"}`}
                    >
                      <Trophy size={8} /> {clip.game_result}
                    </span>
                  )}
                </div>
                <div className="text-xs text-slate-500 tabular-nums">
                  {formatTime(clip.start_ts)} — {formatTime(clip.end_ts)}
                  <span className="text-slate-600 ml-1">
                    ({Math.floor(clipLength / 60)}m {Math.floor(clipLength % 60)}s)
                  </span>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {splits.length > 0 && (
        <div className="bg-slate-800/50 rounded-lg border border-slate-700/50 p-3">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs text-slate-400">Review progress</span>
            <span className="text-xs text-slate-500">
              {approvedClips.size}/{splits.length}
            </span>
          </div>
          <div className="w-full h-1.5 bg-slate-700 rounded-full overflow-hidden">
            <div
              className="h-full bg-green-500 rounded-full transition-all duration-300"
              style={{ width: `${(approvedClips.size / splits.length) * 100}%` }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
