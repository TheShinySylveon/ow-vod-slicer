import { CircleCheckBig, RotateCcw, Sparkles } from "lucide-react";
import HelpTooltip from "../HelpTooltip";
import FileDropZone from "./FileDropZone";
import { formatBytes } from "../../utils/time";

/**
 * Optional outro section of the upload page: reuse the last outro, pick a new
 * file, or fall back to the global default outro configured in Settings.
 */
export default function OutroCard({
  outroFile,
  onOutroFileChange,
  savedOutro,
  reuseSavedOutro,
  onReuseSavedOutroChange,
  defaultOutro,
  uploading,
  outroProgress,
}) {
  return (
    <div className="bg-slate-900/70 border border-slate-800/60 rounded-xl p-6">
      <div className="flex items-center gap-2 mb-4">
        <Sparkles size={20} className="text-yellow-400" />
        <h3 className="text-base font-semibold text-slate-200">Outro Video</h3>
        <span className="text-[11px] text-slate-500 bg-slate-800/80 px-2 py-0.5 rounded-full">Optional</span>
        <HelpTooltip text="A short clip that gets appended to the end of every game clip. Great for subscribe reminders and social links." />
      </div>

      {savedOutro && !outroFile && (
        <label className="flex items-center gap-3 bg-slate-800/40 border border-slate-700/50 rounded-lg p-3.5 mb-3 cursor-pointer hover:bg-slate-800/60 transition-colors">
          <input
            type="checkbox"
            checked={reuseSavedOutro}
            onChange={(e) => onReuseSavedOutroChange(e.target.checked)}
            className="w-4 h-4 rounded border-slate-600 bg-slate-700 text-purple-500 focus:ring-purple-500"
          />
          <div>
            <p className="text-sm text-slate-300">
              Reuse last outro: <span className="text-slate-400">{savedOutro.name}</span>
            </p>
            <p className="text-xs text-slate-600">Added {new Date(savedOutro.date).toLocaleDateString()}</p>
          </div>
        </label>
      )}

      {!reuseSavedOutro &&
        (outroFile ? (
          <div className="flex items-center justify-between bg-slate-800/70 rounded-lg p-4">
            <div>
              <p className="text-sm font-medium text-slate-200">{outroFile.name}</p>
              <p className="text-xs text-slate-500">{formatBytes(outroFile.size)}</p>
            </div>
            {!uploading && (
              <button
                onClick={() => onOutroFileChange(null)}
                className="flex items-center gap-1 text-sm text-slate-400 hover:text-slate-200 transition-colors"
              >
                <RotateCcw size={14} /> Change
              </button>
            )}
          </div>
        ) : (
          <FileDropZone
            accept="video/*"
            label="Drop your outro here"
            sublabel="or click to browse -- short video clip"
            onFile={onOutroFileChange}
            compact
          />
        ))}

      {defaultOutro && !outroFile && !reuseSavedOutro && (
        <div className="flex items-center gap-2 bg-green-500/10 border border-green-500/20 rounded-lg px-3.5 py-2.5 mt-3">
          <CircleCheckBig size={15} className="text-green-400 shrink-0" />
          <p className="text-sm text-green-300">
            Using default outro: <span className="text-green-400/70">{defaultOutro.filename}</span>
          </p>
        </div>
      )}

      {uploading && outroProgress > 0 && (
        <div className="mt-4">
          <div className="flex justify-between text-xs text-slate-400 mb-1.5">
            <span>Uploading outro...</span>
            <span className="font-mono">{outroProgress}%</span>
          </div>
          <div className="h-2 bg-slate-800 rounded-full overflow-hidden">
            <div
              className="h-full bg-gradient-to-r from-yellow-500 to-amber-400 rounded-full transition-all duration-300"
              style={{ width: `${outroProgress}%` }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
