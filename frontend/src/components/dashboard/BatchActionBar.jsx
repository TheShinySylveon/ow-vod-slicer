import { LoaderCircle, Play, Square, SquareCheckBig, Upload } from "lucide-react";
import YoutubeIcon from "../YoutubeIcon";

/**
 * Toolbar above the job list for batch actions: switch between "Process"
 * (jobs in review) and "YouTube" (finished jobs) mode, select all, and run
 * the batch action on the selection.
 */
export default function BatchActionBar({
  batchMode,
  canBatchProcess,
  canBatchUpload,
  onChangeMode,
  selectedIds,
  selectableCount,
  onToggleSelectAll,
  onProcess,
  isProcessing,
  onUpload,
  isUploading,
}) {
  const allSelected = selectedIds.size === selectableCount && selectableCount > 0;

  return (
    <div className="mb-4 flex items-center gap-3 bg-slate-900/70 border border-slate-800/60 rounded-xl px-4 py-3">
      <div className="flex items-center gap-1 bg-slate-800/60 rounded-lg p-0.5">
        {canBatchProcess && (
          <button
            onClick={() => onChangeMode("process")}
            className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${batchMode === "process" ? "bg-purple-600 text-white" : "text-slate-400 hover:text-slate-200"}`}
          >
            Process
          </button>
        )}
        {canBatchUpload && (
          <button
            onClick={() => onChangeMode("upload")}
            className={`px-3 py-1 text-xs font-medium rounded-md transition-colors flex items-center gap-1 ${batchMode === "upload" ? "bg-red-600 text-white" : "text-slate-400 hover:text-slate-200"}`}
          >
            <YoutubeIcon size={12} /> YouTube
          </button>
        )}
      </div>

      <div className="h-4 w-px bg-slate-700" />

      <button
        onClick={onToggleSelectAll}
        className="flex items-center gap-2 text-sm text-slate-400 hover:text-slate-200 transition-colors"
      >
        {allSelected ? (
          <SquareCheckBig size={16} className={batchMode === "upload" ? "text-red-400" : "text-purple-400"} />
        ) : (
          <Square size={16} />
        )}
        {allSelected
          ? "Deselect all"
          : batchMode === "upload"
            ? `Select all done (${selectableCount})`
            : `Select all reviewed (${selectableCount})`}
      </button>

      {selectedIds.size > 0 && (
        <>
          <div className="h-4 w-px bg-slate-700" />
          <span className="text-xs text-slate-500">{selectedIds.size} selected</span>
          {batchMode === "process" ? (
            <button
              onClick={onProcess}
              disabled={isProcessing}
              className="ml-auto flex items-center gap-2 px-4 py-1.5 bg-purple-600 hover:bg-purple-500 disabled:bg-slate-800
                    text-white disabled:text-slate-500 text-sm font-medium rounded-lg transition-all disabled:cursor-not-allowed"
            >
              {isProcessing ? (
                <>
                  <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                  Processing...
                </>
              ) : (
                <>
                  <Play size={14} />
                  Process All Selected
                </>
              )}
            </button>
          ) : (
            <button
              onClick={onUpload}
              disabled={isUploading}
              className="ml-auto flex items-center gap-2 px-4 py-1.5 bg-red-600 hover:bg-red-500 disabled:bg-slate-800
                    text-white disabled:text-slate-500 text-sm font-medium rounded-lg transition-all disabled:cursor-not-allowed"
            >
              {isUploading ? (
                <>
                  <LoaderCircle size={14} className="animate-spin" />
                  Uploading...
                </>
              ) : (
                <>
                  <Upload size={14} />
                  Upload to YouTube
                </>
              )}
            </button>
          )}
        </>
      )}
    </div>
  );
}
