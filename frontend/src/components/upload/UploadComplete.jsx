import { CircleCheckBig } from "lucide-react";

/** Final success screen shown just before redirecting. */
export default function UploadComplete({ isBatch }) {
  return (
    <div className="flex flex-col items-center justify-center py-20 text-center">
      <div className="w-16 h-16 bg-green-500/20 rounded-full flex items-center justify-center mb-4">
        <CircleCheckBig size={32} className="text-green-400" />
      </div>
      <h3 className="text-xl font-semibold text-slate-100 mb-2">
        {isBatch ? "All Uploads Complete!" : "Upload Complete!"}
      </h3>
      <p className="text-slate-400 text-sm">
        {isBatch
          ? "Detection started on all VODs. Taking you to the dashboard..."
          : "Scanning for games... taking you there now."}
      </p>
    </div>
  );
}
