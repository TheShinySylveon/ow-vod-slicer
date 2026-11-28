import { ArrowRight, CircleAlert, CircleCheckBig, FilePlay, Sparkles } from "lucide-react";

/**
 * Shown after a multi-file upload finishes: per-file result list plus a
 * button to start detection on every successfully uploaded VOD.
 */
export default function BatchUploadSummary({ fileStatuses, uploadedJobIds, busy, onStartDetection, onReset }) {
  return (
    <div className="space-y-5">
      <div className="bg-slate-900/70 border border-slate-800/60 rounded-xl p-6">
        <div className="flex items-center gap-2 mb-4">
          <CircleCheckBig size={20} className="text-green-400" />
          <h3 className="text-base font-semibold text-slate-200">Uploads Complete</h3>
        </div>
        <div className="space-y-2">
          {fileStatuses.map((file, index) => (
            <div key={index} className="flex items-center gap-3 py-2 px-3 rounded-lg bg-slate-800/40">
              <FilePlay size={16} className={file.status === "done" ? "text-green-400" : "text-red-400"} />
              <span className="text-sm text-slate-300 flex-1 truncate">{file.name}</span>
              {file.status === "done" && (
                <span className="text-xs text-green-400 flex items-center gap-1">
                  <CircleCheckBig size={12} /> Ready
                </span>
              )}
              {file.status === "error" && (
                <span className="text-xs text-red-400 flex items-center gap-1">
                  <CircleAlert size={12} /> Failed
                </span>
              )}
            </div>
          ))}
        </div>
        <p className="text-xs text-slate-500 mt-3">
          {uploadedJobIds.length} of {fileStatuses.length} VODs uploaded successfully.
        </p>
      </div>

      <button
        onClick={onStartDetection}
        disabled={busy || uploadedJobIds.length === 0}
        className="w-full flex items-center justify-center gap-2.5 py-3.5 bg-purple-600 hover:bg-purple-500 disabled:bg-slate-800
              text-white disabled:text-slate-500 font-semibold rounded-xl transition-all duration-150 disabled:cursor-not-allowed
              shadow-lg shadow-purple-500/10 hover:shadow-purple-500/25 disabled:shadow-none"
      >
        {busy ? (
          <>
            <div className="w-5 h-5 border-2 border-white/30 border-t-white rounded-full animate-spin" />
            Starting Detection...
          </>
        ) : (
          <>
            <Sparkles size={20} />
            Start Detection on All ({uploadedJobIds.length} VODs)
            <ArrowRight size={18} />
          </>
        )}
      </button>

      <button onClick={onReset} className="w-full text-sm text-slate-500 hover:text-slate-300 transition-colors py-2">
        Upload more VODs instead
      </button>
    </div>
  );
}
