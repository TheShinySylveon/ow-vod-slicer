import { ArrowRight, Clock, Square, SquareCheckBig, Trash2 } from "lucide-react";
import { StatusBadge } from "../ui";
import { statusDescription, timeAgo } from "../../utils/format";

/** One VOD/job card in the dashboard list. */
export default function JobRow({ job, onOpen, showCheckbox, selected, batchMode, onToggleSelected, onDelete }) {
  return (
    <div
      onClick={onOpen}
      className="group bg-slate-900/70 hover:bg-slate-800/70 border border-slate-800/60 hover:border-slate-700/60 rounded-xl px-5 py-4 cursor-pointer transition-all duration-150"
    >
      <div className="flex items-center gap-4">
        {showCheckbox && (
          <button
            onClick={(e) => {
              e.stopPropagation();
              onToggleSelected();
            }}
            className="flex-shrink-0 p-0.5"
          >
            {selected ? (
              <SquareCheckBig size={18} className={batchMode === "upload" ? "text-red-400" : "text-purple-400"} />
            ) : (
              <Square size={18} className="text-slate-600 hover:text-slate-400 transition-colors" />
            )}
          </button>
        )}

        <div className="flex-1 min-w-0">
          <p className="text-sm font-medium text-slate-200 truncate group-hover:text-white transition-colors">
            {job.vod_filename}
          </p>
          <div className="flex items-center gap-3 mt-1 text-xs text-slate-500">
            <span className="flex items-center gap-1">
              <Clock size={12} /> {timeAgo(job.created_at)}
            </span>
            {(job.clips?.length || 0) > 0 && (
              <span>
                {job.clips.length} {job.clips.length === 1 ? "game" : "games"}
              </span>
            )}
          </div>
        </div>

        <div className="flex flex-col items-end gap-1 shrink-0">
          <StatusBadge status={job.status} />
          <span className="text-[11px] text-slate-500">{statusDescription(job.status)}</span>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <button
            onClick={(e) => {
              e.stopPropagation();
              onDelete();
            }}
            className="p-2 rounded-lg text-slate-600 hover:text-red-400 hover:bg-red-500/10 transition-colors opacity-0 group-hover:opacity-100"
            title="Delete"
          >
            <Trash2 size={16} />
          </button>
          <ArrowRight size={16} className="text-slate-700 group-hover:text-slate-500 transition-colors" />
        </div>
      </div>
    </div>
  );
}
