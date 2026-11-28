import { Shield } from "lucide-react";

const OVERVIEW_ITEMS = [
  "Create a free Google Cloud project (just a container for the YouTube connection)",
  "Turn on the YouTube upload feature",
  "Set up a simple login screen",
  "Copy two keys into this app",
];

/** First page of the YouTube setup wizard: overview of what's involved. */
export default function IntroStep() {
  return (
    <div className="py-4 space-y-4">
      <p className="text-slate-300 leading-relaxed">
        To upload clips directly to YouTube, we need to connect your Google account. Google requires a quick one-time
        setup to allow apps like this to upload videos on your behalf.
      </p>

      <div className="bg-slate-800/50 border border-slate-700 rounded-xl p-4 space-y-3">
        <h4 className="font-medium text-slate-200 text-sm">What you'll do:</h4>
        <div className="space-y-2">
          {OVERVIEW_ITEMS.map((item, index) => (
            <div key={index} className="flex items-start gap-3">
              <span className="flex-shrink-0 w-6 h-6 bg-red-500/20 text-red-400 rounded-full flex items-center justify-center text-xs font-bold mt-0.5">
                {index + 1}
              </span>
              <span className="text-sm text-slate-400">{item}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="flex items-start gap-3 bg-blue-500/10 border border-blue-500/20 rounded-xl p-4">
        <Shield size={18} className="text-blue-400 shrink-0 mt-0.5" />
        <p className="text-sm text-blue-300/80">
          <strong className="text-blue-300">Your keys stay on your computer.</strong>{" "}
          They're saved in this app's local database and never sent anywhere else. You can remove them anytime.
        </p>
      </div>
    </div>
  );
}
