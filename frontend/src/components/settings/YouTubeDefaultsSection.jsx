import { useState } from "react";
import { LoaderCircle, Save } from "lucide-react";
import { saveYouTubePrivacy } from "../../api/client";
import YoutubeIcon from "../YoutubeIcon";
import StatusMessage from "./StatusMessage";

export default function YouTubeDefaultsSection({ initialPrivacy }) {
  const [privacy, setPrivacy] = useState(initialPrivacy);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState(null);
  const [dirty, setDirty] = useState(false);

  const handleChange = (e) => {
    setPrivacy(e.target.value);
    setDirty(true);
    setMessage(null);
  };

  const handleSave = async () => {
    setSaving(true);
    setMessage(null);
    try {
      await saveYouTubePrivacy(privacy);
      setMessage({ type: "success", text: `Privacy set to ${privacy}.` });
      setDirty(false);
    } catch (err) {
      setMessage({ type: "error", text: err.message || "Failed to save privacy setting." });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="bg-slate-900/60 border border-slate-800/60 rounded-xl p-6">
      <div className="flex items-center gap-3 mb-4">
        <div className="w-10 h-10 bg-red-600/20 rounded-lg flex items-center justify-center">
          <YoutubeIcon className="text-red-400" size={20} />
        </div>
        <div>
          <h2 className="text-lg font-semibold text-slate-100">YouTube Defaults</h2>
          <p className="text-sm text-slate-400">Default privacy level for uploaded clips.</p>
        </div>
      </div>

      <div className="space-y-3">
        <div>
          <label className="text-xs font-medium text-slate-400 mb-1 block">Upload Privacy</label>
          <select
            value={privacy}
            onChange={handleChange}
            className="w-full bg-slate-800/50 border border-slate-700/50 rounded-lg px-4 py-2.5 text-sm text-slate-200 focus:outline-none focus:border-red-500/50 focus:ring-1 focus:ring-red-500/20 appearance-none cursor-pointer"
          >
            <option value="unlisted">Unlisted — anyone with the link can view</option>
            <option value="private">Private — only you can view</option>
            <option value="public">Public — visible to everyone</option>
          </select>
        </div>

        <button
          onClick={handleSave}
          disabled={!dirty || saving}
          className="w-full py-2.5 bg-red-600 hover:bg-red-500 disabled:bg-slate-700 disabled:text-slate-500 text-white text-sm font-medium rounded-lg transition-colors flex items-center justify-center gap-2"
        >
          {saving ? <LoaderCircle className="animate-spin" size={16} /> : <Save size={16} />}
          Save Privacy Setting
        </button>
      </div>

      <StatusMessage message={message} />
    </div>
  );
}
