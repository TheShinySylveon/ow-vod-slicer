import { Eye, EyeOff, Key, Shield } from "lucide-react";
import GuideCallout from "./GuideCallout";

/** Final setup wizard page: inputs for the OAuth Client ID and Client Secret. */
export default function PasteKeysStep({
  clientId,
  setClientId,
  clientSecret,
  setClientSecret,
  showSecret,
  setShowSecret,
  error,
}) {
  return (
    <div className="py-2 space-y-4">
      <p className="text-sm text-slate-400">
        Paste the two values from the Google popup here. You can also find them later on the{" "}
        <strong className="text-slate-300">Credentials</strong> page.
      </p>

      <div className="space-y-4">
        <div>
          <label className="block text-sm font-medium text-slate-300 mb-1.5">
            <Key size={14} className="inline mr-1.5 -mt-0.5" />
            Client ID
          </label>
          <input
            type="text"
            value={clientId}
            onChange={(e) => setClientId(e.target.value)}
            placeholder="Paste your Client ID here..."
            className="w-full px-3 py-2.5 bg-slate-800 border border-slate-700 rounded-lg text-slate-200 text-sm placeholder-slate-600 focus:outline-none focus:ring-2 focus:ring-red-500/40 focus:border-red-500/40"
          />
          <p className="text-xs text-slate-600 mt-1">Looks like: 123456789-abcdefg.apps.googleusercontent.com</p>
        </div>

        <div>
          <label className="block text-sm font-medium text-slate-300 mb-1.5">
            <Shield size={14} className="inline mr-1.5 -mt-0.5" />
            Client Secret
          </label>
          <div className="relative">
            <input
              type={showSecret ? "text" : "password"}
              value={clientSecret}
              onChange={(e) => setClientSecret(e.target.value)}
              placeholder="Paste your Client Secret here..."
              className="w-full px-3 py-2.5 bg-slate-800 border border-slate-700 rounded-lg text-slate-200 text-sm placeholder-slate-600 focus:outline-none focus:ring-2 focus:ring-red-500/40 focus:border-red-500/40 pr-10"
            />
            <button
              onClick={() => setShowSecret(!showSecret)}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300 transition-colors"
              type="button"
            >
              {showSecret ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
          <p className="text-xs text-slate-600 mt-1">Looks like: GOCSPX-abc123def456</p>
        </div>
      </div>

      {error && <div className="bg-red-500/10 border border-red-500/30 rounded-lg p-3 text-sm text-red-300">{error}</div>}

      <GuideCallout variant="success">
        After saving, you'll be able to connect your YouTube account with one click — then upload all your clips at
        once!
      </GuideCallout>
    </div>
  );
}
