import { Clock, Eye } from "lucide-react";
import { formatTimePrecise } from "../../utils/time";

const NUDGES = [
  { delta: -10, label: "-10s" },
  { delta: -1, label: "-1s" },
  { delta: -0.5, label: "-0.5" },
  { delta: 0.5, label: "+0.5" },
  { delta: 1, label: "+1s" },
  { delta: 10, label: "+10s" },
];

/** IN/OUT point card: click-to-type timestamp, nudge buttons, preview and "set to now". */
export default function TimestampCard({
  label,
  value,
  field,
  icon: Icon,
  isEditing,
  tsInputValue,
  tsInputError,
  tsInputRef,
  onStartEdit,
  onInputChange,
  onCommitEdit,
  onCancelEdit,
  onAdjust,
  onSeek,
  onSetToCurrent,
}) {
  return (
    <div
      className={`flex-1 rounded-lg border transition-all ${isEditing ? "border-purple-500 bg-purple-500/10" : "border-slate-700 bg-slate-800/50"}`}
    >
      <div className="flex items-center gap-2 px-3 py-2 border-b border-slate-700/50">
        <Icon size={14} className={isEditing ? "text-purple-400" : "text-slate-500"} />
        <span className="text-xs font-medium text-slate-400 uppercase tracking-wide">{label}</span>
      </div>
      <div className="px-3 py-2">
        {isEditing ? (
          <div className="mb-2">
            <input
              ref={tsInputRef}
              type="text"
              value={tsInputValue}
              onChange={(e) => onInputChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  onCommitEdit();
                } else if (e.key === "Escape") {
                  e.preventDefault();
                  onCancelEdit();
                }
              }}
              onBlur={onCommitEdit}
              className={`w-full text-lg font-mono bg-slate-900 border rounded px-2 py-1 text-slate-100 outline-none transition-colors ${tsInputError ? "border-red-500 bg-red-500/10" : "border-purple-500 focus:border-purple-400"}`}
              placeholder="HH:MM:SS"
              autoFocus
            />
            {tsInputError && <p className="text-[10px] text-red-400 mt-0.5">Use HH:MM:SS, MM:SS, or seconds</p>}
          </div>
        ) : (
          <button
            onClick={() => onStartEdit(field, value)}
            className="text-lg font-mono text-slate-100 mb-2 hover:text-purple-300 cursor-text transition-colors block w-full text-left"
            title="Click to type a timestamp"
          >
            {formatTimePrecise(value)}
          </button>
        )}
        <div className="flex items-center gap-1">
          {NUDGES.map(({ delta, label: nudgeLabel }) => (
            <button
              key={nudgeLabel}
              onClick={() => onAdjust(field, delta)}
              className="px-1.5 py-0.5 text-xs bg-slate-700 hover:bg-slate-600 rounded text-slate-300 transition-colors"
            >
              {nudgeLabel}
            </button>
          ))}
        </div>
        <div className="flex gap-1 mt-1.5">
          <button
            onClick={() => onSeek(value)}
            className="flex items-center gap-1 px-2 py-0.5 text-xs bg-slate-700/50 hover:bg-slate-600 rounded text-slate-400 hover:text-slate-200 transition-colors"
            title="Jump to this point"
          >
            <Eye size={10} /> Preview
          </button>
          <button
            onClick={() => onSetToCurrent(field)}
            className="flex items-center gap-1 px-2 py-0.5 text-xs bg-purple-600/30 hover:bg-purple-600/50 rounded text-purple-300 transition-colors"
            title={`Set ${label} to current playback position`}
          >
            <Clock size={10} /> Set to now
          </button>
        </div>
      </div>
    </div>
  );
}
