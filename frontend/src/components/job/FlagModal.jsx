import { Flag, Link2, X } from "lucide-react";
import { formatTime } from "../../utils/time";
import { GAME_STATE_OPTIONS } from "./helpers";

/** Modal for reporting a detection problem: a game fragment or a misclassified frame. */
export default function FlagModal({
  isOpen,
  flagMode,
  flagData,
  flagSubmitting,
  selectedClipIdx,
  splits,
  currentTime,
  onClose,
  onSubmit,
  onFlagModeChange,
  onFlagDataChange,
}) {
  if (!isOpen) return null;

  const isFragment = flagMode === "fragment";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="bg-slate-900 border border-slate-700 rounded-xl w-full max-w-md mx-4 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-700">
          <div className="flex items-center gap-2">
            {isFragment ? (
              <>
                <Link2 size={16} className="text-blue-400" />
                <h3 className="text-sm font-semibold text-white">Mark as Fragment</h3>
              </>
            ) : (
              <>
                <Flag size={16} className="text-orange-400" />
                <h3 className="text-sm font-semibold text-white">Flag Misclassification</h3>
              </>
            )}
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded hover:bg-slate-700 text-slate-400 hover:text-white transition-colors"
          >
            <X size={16} />
          </button>
        </div>

        {/* Mode tabs */}
        <div className="flex border-b border-slate-700">
          <button
            onClick={() => {
              onFlagModeChange("fragment");
              const defaultTarget = selectedClipIdx > 0 ? selectedClipIdx - 1 : 0;
              onFlagDataChange({ ...flagData, mergeTarget: defaultTarget });
            }}
            className={`flex-1 flex items-center justify-center gap-1.5 px-3 py-2.5 text-xs font-medium transition-colors ${flagMode === "fragment" ? "text-blue-400 border-b-2 border-blue-400 bg-blue-500/5" : "text-slate-500 hover:text-slate-300"}`}
          >
            <Link2 size={13} /> Fragment of Another Game
          </button>
          <button
            onClick={() => {
              onFlagModeChange("misclassification");
              onFlagDataChange({
                ...flagData,
                predicted: flagData.predicted || "gameplay",
                corrected: flagData.corrected || "replay",
              });
            }}
            className={`flex-1 flex items-center justify-center gap-1.5 px-3 py-2.5 text-xs font-medium transition-colors ${flagMode === "misclassification" ? "text-orange-400 border-b-2 border-orange-400 bg-orange-500/5" : "text-slate-500 hover:text-slate-300"}`}
          >
            <Flag size={13} /> Misclassification
          </button>
        </div>

        {/* Body */}
        <div className="p-5 space-y-4">
          {isFragment ? (
            <>
              <div className="text-xs text-blue-300/80 bg-blue-500/10 border border-blue-500/20 rounded-lg px-3 py-2.5 leading-relaxed">
                This tells us that <span className="text-white font-medium">Game {selectedClipIdx + 1}</span> isn't a
                separate game — it's part of another game that got split up incorrectly. This feedback helps improve
                future detections.
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1.5">This clip is actually part of:</label>
                <select
                  value={flagData.mergeTarget ?? ""}
                  onChange={(e) => onFlagDataChange({ ...flagData, mergeTarget: parseInt(e.target.value) })}
                  className="w-full bg-slate-800 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-blue-500 transition-colors"
                >
                  {splits.map(
                    (clip, idx) =>
                      idx !== selectedClipIdx && (
                        <option key={idx} value={idx}>
                          Game {idx + 1} — {formatTime(clip.start_ts)} to {formatTime(clip.end_ts)}
                          {clip.map_name ? ` (${clip.map_name})` : ""}
                        </option>
                      ),
                  )}
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1.5">
                  Anything else? <span className="text-slate-600">(optional)</span>
                </label>
                <textarea
                  value={flagData.notes}
                  onChange={(e) => onFlagDataChange({ ...flagData, notes: e.target.value })}
                  placeholder={`e.g. "Games 2, 3, and 4 are all the same match on King's Row"`}
                  rows={2}
                  className="w-full bg-slate-800 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white placeholder-slate-600 focus:outline-none focus:border-blue-500 transition-colors resize-none"
                />
              </div>
            </>
          ) : (
            <>
              <div className="text-xs text-slate-400 bg-slate-800/50 rounded-lg px-3 py-2">
                Timestamp: <span className="text-white font-mono">{formatTime(currentTime)}</span>
                <span className="text-slate-600 ml-1">({currentTime.toFixed(1)}s)</span>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1.5">Claude classified this as:</label>
                <select
                  value={flagData.predicted}
                  onChange={(e) => onFlagDataChange({ ...flagData, predicted: e.target.value })}
                  className="w-full bg-slate-800 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-blue-500 transition-colors"
                >
                  {GAME_STATE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1.5">It's actually:</label>
                <select
                  value={flagData.corrected}
                  onChange={(e) => onFlagDataChange({ ...flagData, corrected: e.target.value })}
                  className="w-full bg-slate-800 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-blue-500 transition-colors"
                >
                  {GAME_STATE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1.5">
                  How can you tell? <span className="text-slate-600">(optional but very helpful)</span>
                </label>
                <textarea
                  value={flagData.notes}
                  onChange={(e) => onFlagDataChange({ ...flagData, notes: e.target.value })}
                  placeholder={`e.g. "Team 1 / Team 2 header bar visible at top = replay, not gameplay"`}
                  rows={3}
                  className="w-full bg-slate-800 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white placeholder-slate-600 focus:outline-none focus:border-blue-500 transition-colors resize-none"
                />
              </div>
            </>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2 px-5 py-3.5 border-t border-slate-700">
          <button onClick={onClose} className="px-4 py-2 text-sm text-slate-400 hover:text-white transition-colors">
            Cancel
          </button>
          <button
            onClick={onSubmit}
            disabled={flagSubmitting || (flagMode === "misclassification" && flagData.predicted === flagData.corrected)}
            className={`flex items-center gap-1.5 px-4 py-2 text-white text-sm font-medium rounded-lg transition-colors disabled:bg-slate-700 disabled:text-slate-500 disabled:cursor-not-allowed ${isFragment ? "bg-blue-600 hover:bg-blue-500" : "bg-orange-600 hover:bg-orange-500"}`}
          >
            {flagSubmitting ? (
              <>
                <div className="w-3.5 h-3.5 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                Submitting...
              </>
            ) : isFragment ? (
              <>
                <Link2 size={14} /> Mark as Fragment
              </>
            ) : (
              <>
                <Flag size={14} /> Submit Correction
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
