import {
  Check,
  ChevronLeft,
  ChevronRight,
  Flag,
  Link2,
  Map,
  RefreshCw,
  Scissors,
  Shield,
  SkipBack,
  SkipForward,
  TriangleAlert,
  Trophy,
} from "lucide-react";
import TimestampCard from "./TimestampCard";

const KBD_CLASS = "px-1 py-0.5 bg-slate-800 rounded text-slate-500";
const EMPTY_KBD_CLASS = "px-1.5 py-0.5 bg-slate-800 rounded text-slate-500";

const SHORTCUT_HINTS = [
  { keys: "Space", label: " play/pause" },
  { keys: "←→", label: " skip 5s" },
  { keys: "Shift+←→", label: " skip 1s" },
  { keys: "↑↓", label: " prev/next clip" },
  { keys: "I", label: " set start" },
  { keys: "O", label: " set end" },
  { keys: "[ ]", label: " jump to start/end" },
  { keys: "Enter", label: " approve & next" },
];

/**
 * Editor for the selected game: navigation, approve/flag/re-detect actions,
 * metadata (hero, map, result) and the IN/OUT timestamp cards.
 * Shows an empty-state prompt when no game is selected.
 */
export default function ClipEditorPanel({
  selectedClip,
  selectedClipIdx,
  splitsLength,
  color,
  isApproved,
  editingField,
  tsInputValue,
  tsInputError,
  tsInputRef,
  onGoToPrev,
  onGoToNext,
  onApproveAndNext,
  onUnapprove,
  onOpenFlag,
  onUpdateMetadata,
  onAdjustTimestamp,
  onSeek,
  onSetTimestampToCurrent,
  onStartTsEdit,
  onInputChange,
  onCommitTsEdit,
  onCancelTsEdit,
  onRedetectRegion,
  isRedetecting,
}) {
  if (!selectedClip) {
    return (
      <div className="bg-slate-900/70 border border-slate-800/60 border-dashed rounded-xl p-12 text-center">
        <div className="w-14 h-14 bg-slate-800/60 rounded-2xl flex items-center justify-center mx-auto mb-4">
          <Scissors size={26} className="text-slate-600" />
        </div>
        <h3 className="text-base font-semibold text-slate-300 mb-2">Select a game to review</h3>
        <p className="text-sm text-slate-500 max-w-sm mx-auto leading-relaxed">
          Click a game in the sidebar, or click a colored segment on the timeline above. You can preview each clip,
          adjust its timing, and approve it.
        </p>
        <div className="mt-5 flex justify-center">
          <div className="flex items-center gap-3 text-xs text-slate-600 bg-slate-800/30 rounded-lg px-4 py-2">
            <span>
              <kbd className={EMPTY_KBD_CLASS}>Space</kbd> play
            </span>
            <span>
              <kbd className={EMPTY_KBD_CLASS}>I</kbd>/<kbd className={EMPTY_KBD_CLASS}>O</kbd> set in/out
            </span>
            <span>
              <kbd className={EMPTY_KBD_CLASS}>Enter</kbd> approve
            </span>
          </div>
        </div>
      </div>
    );
  }

  const clipLength = selectedClip.end_ts - selectedClip.start_ts;
  const timestampCardProps = {
    tsInputValue,
    tsInputError,
    tsInputRef,
    onStartEdit: onStartTsEdit,
    onInputChange,
    onCommitEdit: onCommitTsEdit,
    onCancelEdit: onCancelTsEdit,
    onAdjust: onAdjustTimestamp,
    onSeek,
    onSetToCurrent: onSetTimestampToCurrent,
  };

  return (
    <div className={`bg-slate-900 border rounded-xl overflow-hidden ${color.border}`}>
      {/* Header: navigation + actions */}
      <div className={`flex items-center justify-between px-4 py-2.5 ${color.bg} bg-opacity-20 border-b ${color.border}`}>
        <div className="flex items-center gap-3">
          <button
            onClick={onGoToPrev}
            disabled={selectedClipIdx === 0}
            className="p-1 rounded hover:bg-black/20 disabled:opacity-30 text-white transition-colors"
          >
            <ChevronLeft size={18} />
          </button>
          <span className="text-sm font-semibold text-white">
            Game {selectedClipIdx + 1} of {splitsLength}
          </span>
          <button
            onClick={onGoToNext}
            disabled={selectedClipIdx === splitsLength - 1}
            className="p-1 rounded hover:bg-black/20 disabled:opacity-30 text-white transition-colors"
          >
            <ChevronRight size={18} />
          </button>
        </div>
        <div className="flex items-center gap-2">
          {onRedetectRegion && (
            <button
              onClick={onRedetectRegion}
              disabled={isRedetecting}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-purple-600/60 hover:bg-purple-600 text-white text-xs font-medium rounded-md transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              title="Re-detect games around this clip using AI (replaces this clip with fresh detection)"
            >
              <RefreshCw size={14} className={isRedetecting ? "animate-spin" : ""} />
              {isRedetecting ? "Re-detecting..." : "Re-detect"}
            </button>
          )}
          <button
            onClick={() => onOpenFlag("fragment")}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-blue-600/60 hover:bg-blue-600 text-white text-xs font-medium rounded-md transition-colors"
            title="Mark this clip as a fragment of another game (split incorrectly)"
          >
            <Link2 size={14} /> Fragment
          </button>
          <button
            onClick={() => onOpenFlag("misclassification")}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-orange-600/60 hover:bg-orange-600 text-white text-xs font-medium rounded-md transition-colors"
            title="Flag a misclassification at the current timestamp"
          >
            <Flag size={14} /> Flag
          </button>
          {isApproved ? (
            <button
              onClick={() => onUnapprove(selectedClipIdx)}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-green-600 hover:bg-green-500 text-white text-xs font-medium rounded-md transition-colors"
            >
              <Check size={14} /> Approved
            </button>
          ) : (
            <button
              onClick={onApproveAndNext}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-green-600/80 hover:bg-green-600 text-white text-xs font-medium rounded-md transition-colors"
            >
              <Check size={14} />
              Approve
              {selectedClipIdx < splitsLength - 1 ? " & Next" : ""}
            </button>
          )}
        </div>
      </div>

      {selectedClip.needs_review && (
        <div className="flex items-center gap-2 px-4 py-2 bg-orange-500/10 border-b border-orange-500/20">
          <TriangleAlert size={14} className="text-orange-400 shrink-0" />
          <span className="text-xs text-orange-300">
            This game exceeded 30 minutes and was auto-capped. Please verify the start and end timestamps manually.
          </span>
        </div>
      )}

      {/* Metadata row */}
      <div className="flex items-center gap-3 px-4 py-2.5 border-b border-slate-800/50 bg-slate-800/20 flex-wrap">
        <div className="flex items-center gap-1.5">
          <Shield size={12} className="text-blue-400 shrink-0" />
          <input
            type="text"
            value={selectedClip.hero || ""}
            onChange={(e) => onUpdateMetadata("hero", e.target.value)}
            placeholder="Hero"
            className="bg-slate-800 border border-slate-700 rounded px-2 py-0.5 text-xs text-blue-200 placeholder-slate-600 w-24 focus:outline-none focus:border-blue-500 transition-colors"
          />
        </div>
        <div className="flex items-center gap-1.5">
          <Map size={12} className="text-emerald-400 shrink-0" />
          <input
            type="text"
            value={selectedClip.map_name || ""}
            onChange={(e) => onUpdateMetadata("map_name", e.target.value)}
            placeholder="Map"
            className="bg-slate-800 border border-slate-700 rounded px-2 py-0.5 text-xs text-emerald-200 placeholder-slate-600 w-28 focus:outline-none focus:border-emerald-500 transition-colors"
          />
        </div>
        <div className="flex items-center gap-1.5">
          <Trophy size={12} className="text-yellow-400 shrink-0" />
          <div className="flex rounded overflow-hidden border border-slate-700">
            {["victory", "defeat", "draw"].map((result) => (
              <button
                key={result}
                onClick={() => onUpdateMetadata("game_result", selectedClip.game_result === result ? null : result)}
                className={`px-2 py-0.5 text-[10px] font-medium capitalize transition-colors ${selectedClip.game_result === result ? (result === "victory" ? "bg-green-600 text-white" : result === "defeat" ? "bg-red-600 text-white" : "bg-yellow-600 text-white") : "bg-slate-800 text-slate-500 hover:text-slate-300"}`}
              >
                {result}
              </button>
            ))}
          </div>
        </div>
        <span className="text-xs text-slate-500 ml-auto">
          {Math.floor(clipLength / 60)}m {Math.floor(clipLength % 60)}s
        </span>
      </div>

      {/* IN / OUT cards */}
      <div className="p-4">
        <div className="flex gap-3">
          <TimestampCard
            label="Start"
            value={selectedClip.start_ts}
            field="start"
            icon={SkipBack}
            isEditing={editingField === "start"}
            {...timestampCardProps}
          />
          <TimestampCard
            label="End"
            value={selectedClip.end_ts}
            field="end"
            icon={SkipForward}
            isEditing={editingField === "end"}
            {...timestampCardProps}
          />
        </div>
      </div>

      {/* Keyboard shortcut legend */}
      <div className="px-4 pb-3">
        <div className="text-[10px] text-slate-600 flex flex-wrap gap-x-4 gap-y-0.5">
          {SHORTCUT_HINTS.map(({ keys, label }) => (
            <span key={keys}>
              <kbd className={KBD_CLASS}>{keys}</kbd>
              {label}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
