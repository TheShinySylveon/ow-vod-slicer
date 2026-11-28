import { LoaderCircle } from "lucide-react";

/** Progress banner for an in-flight batch YouTube upload. */
export default function YouTubeUploadProgress({ status }) {
  const total = status.total_uploaded + status.total_uploading + status.total_pending + status.total_errors;
  // Errors count as "finished" for the progress bar.
  const percent = total ? ((status.total_uploaded + status.total_errors) / total) * 100 : 0;

  return (
    <div className="bg-red-500/5 border border-red-500/20 rounded-xl p-4 mb-4">
      <div className="flex items-center justify-between mb-2">
        <span className="text-sm font-medium text-red-300 flex items-center gap-2">
          <LoaderCircle size={16} className="animate-spin" />
          Uploading to YouTube...
        </span>
        <span className="text-xs text-slate-500 font-mono">
          {status.total_uploaded}/{total} clips done
        </span>
      </div>
      <div className="h-1.5 bg-slate-800 rounded-full overflow-hidden">
        <div
          className="h-full bg-gradient-to-r from-red-600 to-red-400 rounded-full transition-all duration-500"
          style={{ width: `${percent}%` }}
        />
      </div>
    </div>
  );
}
