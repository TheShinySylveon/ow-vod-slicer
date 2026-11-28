import { useState } from "react";
import { Check, Film, LoaderCircle, Trash2, Upload } from "lucide-react";
import { removeGlobalOutro, uploadGlobalOutro } from "../../api/client";
import StatusMessage from "./StatusMessage";

export default function DefaultOutroSection({ initialConfigured, initialFilename }) {
  const [configured, setConfigured] = useState(initialConfigured);
  const [filename, setFilename] = useState(initialFilename);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const [uploadProgress, setUploadProgress] = useState(0);

  const handleRemove = async () => {
    setBusy(true);
    setMessage(null);
    try {
      await removeGlobalOutro();
      setConfigured(false);
      setFilename("");
      setMessage({ type: "success", text: "Default outro removed." });
    } catch (err) {
      setMessage({ type: "error", text: err.message || "Failed to remove outro." });
    } finally {
      setBusy(false);
    }
  };

  const handleFileChange = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setMessage(null);
    setUploadProgress(0);
    try {
      const res = await uploadGlobalOutro(file, setUploadProgress);
      setConfigured(true);
      setFilename(res.data.filename || file.name);
      setMessage({ type: "success", text: "Default outro uploaded." });
    } catch (err) {
      setMessage({ type: "error", text: err.message || "Failed to upload outro." });
    } finally {
      setBusy(false);
      setUploadProgress(0);
      // Reset so selecting the same file again re-triggers onChange
      e.target.value = "";
    }
  };

  return (
    <div className="bg-slate-900/60 border border-slate-800/60 rounded-xl p-6">
      <div className="flex items-center gap-3 mb-4">
        <div className="w-10 h-10 bg-amber-600/20 rounded-lg flex items-center justify-center">
          <Film className="text-amber-400" size={20} />
        </div>
        <div>
          <h2 className="text-lg font-semibold text-slate-100">Default Outro</h2>
          <p className="text-sm text-slate-400">
            A default outro video appended to every clip. Can be overridden per-job on the Upload page.
          </p>
        </div>
      </div>

      {configured ? (
        <div className="flex items-center justify-between bg-green-500/10 border border-green-500/20 rounded-lg px-4 py-3 mb-4">
          <div className="flex items-center gap-2">
            <Check className="text-green-400" size={16} />
            <span className="text-sm text-green-300">
              {"Current outro: "}
              <span className="text-green-400/70">{filename}</span>
            </span>
          </div>
          <button
            onClick={handleRemove}
            disabled={busy}
            className="flex items-center gap-1.5 text-sm text-red-400 hover:text-red-300 transition-colors disabled:opacity-50"
          >
            <Trash2 size={14} />
            Remove
          </button>
        </div>
      ) : (
        <div className="bg-slate-800/40 border border-slate-700/40 rounded-lg px-4 py-3 mb-4">
          <span className="text-sm text-slate-400">
            No default outro configured. You can still add one per-job during upload.
          </span>
        </div>
      )}

      <div className="space-y-3">
        <label
          className={`flex items-center justify-center gap-2 w-full py-2.5 rounded-lg text-sm font-medium transition-colors cursor-pointer ${busy ? "bg-slate-700 text-slate-500 cursor-not-allowed" : "bg-amber-600 hover:bg-amber-500 text-white"}`}
        >
          {busy ? <LoaderCircle className="animate-spin" size={16} /> : <Upload size={16} />}
          {configured ? "Replace Outro" : "Upload Outro"}
          <input type="file" accept="video/*" onChange={handleFileChange} disabled={busy} className="hidden" />
        </label>

        {busy && uploadProgress > 0 && (
          <div>
            <div className="flex justify-between text-xs text-slate-400 mb-1">
              <span>Uploading...</span>
              <span className="font-mono">{uploadProgress}%</span>
            </div>
            <div className="h-2 bg-slate-800 rounded-full overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-amber-500 to-yellow-400 rounded-full transition-all duration-300"
                style={{ width: `${uploadProgress}%` }}
              />
            </div>
          </div>
        )}
      </div>

      <StatusMessage message={message} />

      <p className="mt-4 text-xs text-slate-500">
        This outro is automatically used for all new jobs unless you upload a different one during the upload
        step.
      </p>
    </div>
  );
}
